import json
import os
from datetime import date, datetime
from pathlib import Path
from unittest import TestCase

from django.http import HttpResponseRedirect
from watchdog.observers import Observer

from forsendelsesportal.util import (
    ResponseThen,
    RunningFileCounter,
    TaggedJSONDecoder,
    TaggedJSONEncoder,
    dict_merge,
)


class UtilTest(TestCase):
    def test_dict_merge(self):
        self.assertEqual(
            dict_merge({"a": 1, "b": 2}, {"a": None, "b": 3, "c": 4}),
            {"a": 1, "b": 3, "c": 4},
        )


class ResponseThenTest(TestCase):
    def test_response_then(self):
        foo = {"bar": False}

        def run():
            foo["bar"] = True

        response = ResponseThen(HttpResponseRedirect("/"), run)
        response.close()
        self.assertTrue(foo["bar"])


class RunningFileCounterTest(TestCase):

    def test_counter_one_hit(self):
        work_dir = Path("/tmp") / "running_file_counter_test"
        work_dir.mkdir(exist_ok=True)
        try:

            observer = Observer()
            marker = {"hits": 0, "args": []}

            def callback(*args):
                marker["hits"] += 1
                marker["args"].append(args)
                observer.stop()

            counter = RunningFileCounter([".test"], 1, callback)
            observer.schedule(
                counter,
                str(work_dir),
                recursive=False,
            )

            observer.start()
            file1 = work_dir / "foo.test"
            file1.write_bytes(b"testdata")
            observer.join()
            self.assertEqual(marker["hits"], 1)
            self.assertEqual(
                marker["args"], [("/tmp/running_file_counter_test/foo.test", 1)]
            )

        finally:
            for file in work_dir.iterdir():
                file.unlink()
            work_dir.rmdir()

    def test_counter_one_empty(self):
        work_dir = Path("/tmp") / "running_file_counter_test"
        work_dir.mkdir(exist_ok=True)
        try:

            observer = Observer()
            marker = {"hits": 0, "args": []}

            def callback(*args):
                marker["hits"] += 1
                marker["args"].append(args)
                observer.stop()

            counter = RunningFileCounter([".test"], 1, callback)
            observer.schedule(
                counter,
                str(work_dir),
                recursive=False,
            )

            observer.start()
            file1 = work_dir / "foo1.test"
            file1.write_bytes(b"")
            self.assertEqual(os.path.getsize(file1), 0)
            file2 = work_dir / "foo2.test"
            file2.write_bytes(b"test")
            observer.join()
            self.assertEqual(marker["hits"], 1)

        finally:
            for file in work_dir.iterdir():
                file.unlink()
            work_dir.rmdir()

    def test_counter_one_wrong_suffix(self):
        work_dir = Path("/tmp") / "running_file_counter_test"
        work_dir.mkdir(exist_ok=True)
        try:

            observer = Observer()
            marker = {"hits": 0, "args": []}

            def callback(*args):
                marker["hits"] += 1
                marker["args"].append(args)
                observer.stop()

            counter = RunningFileCounter([".test"], 1, callback)
            observer.schedule(
                counter,
                str(work_dir),
                recursive=False,
            )

            observer.start()
            file1 = work_dir / "foo.txt"
            file1.write_bytes(b"test")
            file2 = work_dir / "foo.test"
            file2.write_bytes(b"test")
            observer.join()
            self.assertEqual(marker["hits"], 1)
            self.assertEqual(
                marker["args"], [("/tmp/running_file_counter_test/foo.test", 1)]
            )

        finally:
            for file in work_dir.iterdir():
                file.unlink()
            work_dir.rmdir()

    def test_counter_ten_files(self):
        work_dir = Path("/tmp") / "running_file_counter_test"
        work_dir.mkdir(exist_ok=True)
        try:
            observer = Observer()
            marker = {"hits": 0, "args": []}

            def callback(file_path_str, count):
                marker["hits"] += 1
                marker["args"].append((file_path_str, count))
                if count >= 10:
                    observer.stop()

            counter = RunningFileCounter([".test"], 1, callback)
            observer.schedule(
                counter,
                str(work_dir),
                recursive=False,
            )

            observer.start()
            for i in range(0, 5):
                file = work_dir / f"foo{i}.test"
                file.write_bytes(b"test")

            # Extra write. Should trigger callback, but not increment count
            file = work_dir / "foo0.test"
            file.write_bytes(b"test")

            for i in range(5, 10):
                file = work_dir / f"foo{i}.test"
                file.write_bytes(b"test")

            observer.join()
            self.assertEqual(marker["hits"], 11)
            self.assertEqual(
                marker["args"],
                [
                    ("/tmp/running_file_counter_test/foo0.test", 1),
                    ("/tmp/running_file_counter_test/foo1.test", 2),
                    ("/tmp/running_file_counter_test/foo2.test", 3),
                    ("/tmp/running_file_counter_test/foo3.test", 4),
                    ("/tmp/running_file_counter_test/foo4.test", 5),
                    ("/tmp/running_file_counter_test/foo0.test", 5),  # Extra call here
                    ("/tmp/running_file_counter_test/foo5.test", 6),
                    ("/tmp/running_file_counter_test/foo6.test", 7),
                    ("/tmp/running_file_counter_test/foo7.test", 8),
                    ("/tmp/running_file_counter_test/foo8.test", 9),
                    ("/tmp/running_file_counter_test/foo9.test", 10),
                ],
            )

        finally:
            for file in work_dir.iterdir():
                file.unlink()
            work_dir.rmdir()


class TaggedJSONEncoderTest(TestCase):
    def test_encode_date(self):
        self.assertEqual(
            json.dumps({"foo": date(2026, 1, 2)}, cls=TaggedJSONEncoder),
            '{"foo": {"$type": "date", "value": "2026-01-02"}}',
        )

    def test_encode_datetime(self):
        self.assertEqual(
            json.dumps({"foo": datetime(2026, 1, 2, 3, 4, 5)}, cls=TaggedJSONEncoder),
            '{"foo": {"$type": "datetime", "value": "2026-01-02T03:04:05"}}',
        )

    def test_encode_string(self):
        self.assertEqual(
            json.dumps({"foo": "2026-01-02"}, cls=TaggedJSONEncoder),
            '{"foo": "2026-01-02"}',
        )

    def test_encode_unencodeable(self):
        with self.assertRaises(TypeError):
            json.dumps({"foo": self}, cls=TaggedJSONEncoder)


class TaggedJSONDecoderTest(TestCase):
    def test_decode_date(self):
        self.assertEqual(
            json.loads(
                '{"foo": {"$type": "date", "value": "2026-01-02"}}',
                cls=TaggedJSONDecoder,
            ),
            {"foo": date(2026, 1, 2)},
        )

    def test_decode_datetime(self):
        self.assertEqual(
            json.loads(
                '{"foo": {"$type": "datetime", "value": "2026-01-02T03:04:05"}}',
                cls=TaggedJSONDecoder,
            ),
            {"foo": datetime(2026, 1, 2, 3, 4, 5)},
        )

    def test_decode_string(self):
        self.assertEqual(
            json.loads('{"foo": "2026-01-02"}', cls=TaggedJSONDecoder),
            {"foo": "2026-01-02"},
        )

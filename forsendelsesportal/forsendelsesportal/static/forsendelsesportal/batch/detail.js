const create_job_data = JSON.parse(document.getElementById("create_job_data").textContent);
const protocol = window.location.protocol === "https:" ? "wss" : "ws";

const job_types = [];
for (let element of document.querySelectorAll("[data-progress-bar-for]")) {
    const job_type = element.getAttribute("data-progress-bar-for");
    job_types.push(job_type);
}

const progress_state = {};
const completed_document_ids = create_job_data["completed_document_ids"] || {};
// TODO: nogle id's kan være opstået mellem page-load og første websocket-besked
// Hent alle ids med ajax fra et view
fetch(create_job_data["id_map_base_url"]).then((response) => {
    response.json().then((data) => {
        console.log(data);
        for (let id in data) {
            completed_document_ids[id] = data[id];
        }
    });
});




const failed_document_ids = create_job_data["failed_document_ids"] || {};
const renderer = document.getElementById("document-view");
const renderer_base = renderer.getAttribute("data-base");
const renderer_placeholder = document.getElementById("document-view-placeholder");
const renderer_loading = document.getElementById("document-view-loading");

renderer.addEventListener("load", () => {
    renderer.classList.remove("d-none");
    renderer_placeholder.classList.add("d-none");
    renderer_loading.classList.add("d-none");
});

for (let job_type of job_types) {

    let counters = {};
    for (let element of document.querySelectorAll(`[data-progress-counter-for="${job_type}"]`)) {
        const progress_type = element.getAttribute("data-progress-type");
        counters[progress_type] = element;
    }
    const tooltip_element = document.querySelector(`[data-progress-tooltip-for="${job_type}"]`);

    progress_state[job_type] = {
        values: {
            pending: 0,
            completed: 0,
            failed: 0,
        },
        elements: {
            bar: document.querySelector(`[data-progress-bar-for="${job_type}"]`),
            counter: counters,
            tooltip: new bootstrap.Tooltip(tooltip_element),
        }
    }
}


function setProgress(job_type, pending, completed, failed) {
    const job_progress_state = progress_state[job_type];
    if (pending !== job_progress_state.values.pending || completed !== job_progress_state.values.completed || failed !== job_progress_state.values.failed) {
        // Only hit the DOM if there's anything to change
        job_progress_state.values.pending = pending;
        job_progress_state.values.completed = completed;
        job_progress_state.values.failed = failed;
        const total = pending + completed + failed;

        job_progress_state.elements.bar.style.width = (100 * (completed + failed) / total) + "%";
        if (job_progress_state.elements.counter["completed"]) {
            job_progress_state.elements.counter["completed"].textContent = completed;
        }
        if (job_progress_state.elements.counter["failed"]) {
            job_progress_state.elements.counter["failed"].textContent = failed;
        }
        if (job_progress_state.elements.counter["total"]) {
            job_progress_state.elements.counter["total"].textContent = total;
        }
        job_progress_state.elements.tooltip.setContent({".tooltip-inner": `${failed} fejlede, ${completed} gennemført, ud af ${total}`});
        if (failed > 0) {
            job_progress_state.elements.bar.classList.add("bg-danger");
        }
    }
}

// Initial progress data
const progress_data = create_job_data["progress_data"];
if (progress_data) {
    const set_key = create_job_data["set_key"];
    for (let job_type of job_types) {
        const prefix = (job_type === "total") ? set_key : (set_key+":"+job_type);
        setProgress(job_type, progress_data[prefix + ":pending"], progress_data[prefix + ":completed"], progress_data[prefix + ":failed"]);
    }
}


// Update progress with data from websocket
const jobSocket = new WebSocket(
    `${protocol}://${window.location.host}/documentbatch/${create_job_data.batch_pk}/ws`,
);
jobSocket.addEventListener("message", (e) => {
    const data = JSON.parse(e.data);
    console.log(data);
    const progress = data["progress"];
    let total_pending = 0;
    let total_completed = 0;
    let total_failed = 0;
    for (let job_type of job_types) {
        const set_key = data["set_key"];
        if (job_type !== "total") {
            const prefix = job_type === "total" ? (set_key) : (set_key + ":" + job_type);
            const pending = progress[prefix + ":pending"];
            const completed = progress[prefix + ":completed"];
            const failed = progress[prefix + ":failed"];
            setProgress(job_type, pending, completed, failed);
            total_pending += pending;
            total_completed += completed;
            total_failed += failed;
        }
        setProgress("total", total_pending, total_completed, total_failed);
    }


    const document_map = data["return_value"];
    if (document_map) {
        const completed_ids = data["completed_ids"];
        const failed_ids = data["failed_ids"];
        if (completed_ids) {
            for (let id of completed_ids) {
                if (id in document_map) {
                    completed_document_ids[id] = document_map[id];
                }
            }
        }
        if (failed_ids) {
            for (let id of failed_ids) {
                if (id in document_map) {
                    failed_document_ids[id] = document_map[id];
                }
            }
        }
        // TODO: Vis disse i en slags liste?
        console.log("completed_document_ids", completed_document_ids);
        console.log("failed_document_ids", failed_document_ids);
    }
});


const search_field = document.getElementById("recipient-search");
search_field.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
        const searched_id = search_field.value;
        document_id = completed_document_ids[searched_id] || failed_document_ids[searched_id];
        if (document_id !== undefined) {
            let url = renderer_base.replace("0", document_id);
            renderer.src = url;
            renderer.classList.add("d-none");
            renderer_placeholder.classList.add("d-none");
            renderer_loading.classList.remove("d-none");
        }
    }
});

const create_job_data = JSON.parse(document.getElementById("create_job_data").textContent);
const protocol = window.location.protocol === "https:" ? "wss" : "ws";
let currently_selected_value;


const job_types = [];
for (let element of document.querySelectorAll("[data-progress-bar-for]")) {
    const job_type = element.getAttribute("data-progress-bar-for");
    job_types.push(job_type);
}

const progress_state = {};
const completed_document_ids = create_job_data["completed_document_ids"] || {};
setLines(
    create_job_data["recipient_ids"].split(",")
);
reRenderList(0);

// nogle id's kan være opstået mellem page-load og første websocket-besked
// Hent alle ids med ajax fra et view
fetch(create_job_data["id_map_base_url"]).then((response) => {
    response.json().then((data) => {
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
    const total = create_job_data["total_counts"][job_type];
    progress_state[job_type].textContent = total;
    progress_state[job_type].elements.tooltip.setContent({".tooltip-inner": `0 fejlede, 0 gennemført, ud af ${total}`});
}


function setProgress(job_type, pending, completed, failed) {
    const job_progress_state = progress_state[job_type];
    if (pending !== job_progress_state.values.pending || completed !== job_progress_state.values.completed || failed !== job_progress_state.values.failed) {
        // Only hit the DOM if there's anything to change
        job_progress_state.values.pending = pending;
        job_progress_state.values.completed = completed;
        job_progress_state.values.failed = failed;
        const total = create_job_data["total_counts"][job_type];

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
    updateProgress(progress_data, create_job_data["set_key"], ["total", "eskat", "dafo", "odt", "pdf", "cleanup"]);
}


function updateProgress(data, set_key, job_types_now) {
    let total_pending = 0;
    let total_completed = 0;
    let total_failed = 0;
    for (let job_type of job_types_now) {
        if (job_type !== "total") {
            const prefix = job_type === "total" ? (set_key) : (set_key + ":" + job_type);
            const pending = data[prefix + ":pending"];
            const completed = data[prefix + ":completed"];
            const failed = data[prefix + ":failed"];
            setProgress(job_type, pending, completed, failed);
            total_pending += pending;
            total_completed += completed;
            total_failed += failed;
        }
        if (job_types_now.includes("total")) {
            setProgress("total", total_pending, total_completed, total_failed);
        }
    }
}



// Update progress with data from websocket
const jobSocket = new WebSocket(
    `${protocol}://${window.location.host}/documentbatch/${create_job_data.batch_pk}/ws`,
);
jobSocket.addEventListener("message", (e) => {
    const data = JSON.parse(e.data);

    const job_types_now = data["job_type"] === "eboks" ? ["eboks"] : ["total", "eskat", "dafo", "odt", "pdf", "cleanup"];

    updateProgress(data["progress"], data["set_key"], job_types_now);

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
        console.log("completed_document_ids", completed_document_ids);
        console.log("failed_document_ids", failed_document_ids);
    }
});


function createListItem(value) {
    let line_display = document.createElement("button");
    line_display.setAttribute("type", "button");
    line_display.setAttribute("data-id", value);
    line_display.classList.add("list-group-item", "list-group-item-action");
    line_display.textContent = value;
    line_display.addEventListener("click", function() {

        let id = this.getAttribute("data-id");
        currently_selected_value = id;
        for (let child of this.parentElement.children) {
            child.classList.remove("active");
        }
        this.classList.add("active");
        const document_id = completed_document_ids[id] || failed_document_ids[id];

        if (document_id) {
            renderer.src = renderer_base.replace("0", document_id);
            renderer.classList.add("d-none");
            renderer_placeholder.classList.add("d-none");
            renderer_loading.classList.remove("d-none");
        }
    });
    lines_display.append(line_display);
    return line_display;
}

function updateListItem(element, value, selected) {
    element.textContent = value;
    element.setAttribute("data-id", value);
    element.classList.toggle("active", selected);
}


const eboks_button = document.getElementById("eboks-send");
const eboks_progress_container = document.getElementById("eboks-progress");
eboks_button.addEventListener("click", function() {
    if (confirm("Er du sikker på at du vil begynde afsendelsen til e-boks?")) {
        const url = create_job_data["eboks_url"];

        eboks_progress_container.classList.remove("d-none")
        eboks_button.setAttribute("disabled", "disabled");

        const data = new FormData();
        data.append("csrfmiddlewaretoken", document.querySelector("[name=csrfmiddlewaretoken]").value)
        fetch(url, {
            "method": "POST",
            "body": data
        }).then((response) => {
            response.json().then((data) => {
                console.log(data);
            });
        });
    }
});

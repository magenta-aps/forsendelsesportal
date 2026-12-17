const job_data_element = document.getElementById("job_data");
const job_data = JSON.parse(job_data_element.textContent);
const protocol = window.location.protocol === "https:" ? "wss" : "ws";
let currently_selected_value;
let all_lines;

const list_item_prototype = document.getElementById("list-item-prototype");
const filter = document.getElementById("filter");

const job_types = [];
for (let element of document.querySelectorAll("[data-progress-bar-for]")) {
    const job_type = element.getAttribute("data-progress-bar-for");
    job_types.push(job_type);
}


const eboks_button = document.getElementById("eboks-send");
const eboks_progress_container = document.getElementById("eboks-progress");

const renderer = document.getElementById("document-view");
const renderer_base = renderer.getAttribute("data-base");
const renderer_placeholder = document.getElementById("document-view-placeholder");
const renderer_loading = document.getElementById("document-view-loading");

renderer.addEventListener("load", () => {
    renderer.classList.remove("d-none");
    renderer_placeholder.classList.add("d-none");
    renderer_loading.classList.add("d-none");
});


const document_id_map = job_data["document_id_map"];
let batch_state;

class Job {
    constructor(completed_document_ids, failed_document_ids, progress_data, set_key, total_counts) {
        this.completed_document_ids = new Set(completed_document_ids);
        this.failed_document_ids = new Set(failed_document_ids);
        this.progress_data = progress_data;
        this.set_key = set_key;
        this.total_counts = total_counts;
        this.progress_state = {};
    }

    subjobs = [];

    on_load() {

        for (let job_type of this.subjobs) {
            if (job_type) {
                const total = this.total_counts[job_type];

                let counters = {};
                for (let element of document.querySelectorAll(`[data-progress-counter-for="${job_type}"]`)) {
                    const progress_type = element.getAttribute("data-progress-type");
                    counters[progress_type] = element;
                }
                const tooltip_element = document.querySelector(`[data-progress-tooltip-for="${job_type}"]`);
                this.progress_state[job_type] = {
                    values: {
                        pending: 0,
                        completed: 0,
                        failed: 0,
                    },
                    elements: {
                        bar: document.querySelector(`[data-progress-bar-for="${job_type}"]`),
                        counter: counters,  // failed, completed, total
                        tooltip: new bootstrap.Tooltip(tooltip_element),
                    },
                    textContent: total,
                }

                this.progress_state[job_type].elements.tooltip.setContent({".tooltip-inner": this.tooltip_text(0, 0, total)});
            }
        }

        // Initial progress data
        let progress_data = this.progress_data;
        if (progress_data) {
            // updateProgress(progress_data, this.set_key, Object.keys(this.total_counts));
            this.update_progress(progress_data);
        }
    }

    on_message(data) {
        if (data["set_key"] === this.set_key) {
            // updateProgress(data["progress"], this.set_key, this.subjobs);
            this.update_progress(data["progress"]);

            if (this.subjobs.includes(data.job_type)) {
                this.update_documents(data);
            }
        }
    }

    update_progress(progress_data) {
        let total_pending = 0;
        let total_completed = 0;
        let total_failed = 0;
        for (let job_type of this.subjobs) {
            if (job_type !== "total") {
                const prefix = job_type === "total" ? (this.set_key) : (this.set_key + ":" + job_type);
                const pending = progress_data[prefix + ":pending"];
                const completed = progress_data[prefix + ":completed"];
                const failed = progress_data[prefix + ":failed"];
                if (pending !== undefined && completed !== undefined && failed !== undefined) {
                    this.set_progress(job_type, pending, completed, failed);
                    total_pending += pending;
                    total_completed += completed;
                    total_failed += failed;
                }
            }
        }

        if (this.subjobs.includes("total")) {
            this.set_progress("total", total_pending, total_completed, total_failed);
        }
    }

    set_progress(job_type, pending, completed, failed) {
        const job_progress_state = this.progress_state[job_type];
        if (
            job_progress_state
            && (pending !== undefined && !isNaN(pending))
            && (completed !== undefined && !isNaN(completed))
            && (failed !== undefined && !isNaN(failed))
            && (pending !== job_progress_state.values.pending || completed !== job_progress_state.values.completed || failed !== job_progress_state.values.failed)
        ) {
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
            job_progress_state.elements.tooltip.setContent({".tooltip-inner": this.tooltip_text(failed, completed, total)});
        }
    }

    update_documents(data) {
    }

    update_listicon(value, container, status) {
        const create_success = this.completed_document_ids.has(value);
        const create_failure = this.failed_document_ids.has(value);
        container.classList.toggle("d-none", !(create_success || create_failure));
        container.classList.toggle("completed", create_success);
        container.classList.toggle("failed", create_failure);
        status.textContent = (create_success || create_failure) ? (create_success ? "check" : "clear") : "";
    }

    filter_pending(id) {
        return !(this.completed_document_ids.has(id)) && !(this.failed_document_ids.has(id));
    }
    filter_completed(id) {
        return this.completed_document_ids.has(id);
    }
    filter_failed(id) {
        return this.failed_document_ids.has(id);
    }

    tooltip_text(failed, completed, total) {
        return gettext("%(failed)s fejlede, %(completed)s gennemført, ud af %(total)s")
            .replace("%(failed)s", failed)
            .replace("%(completed)s", completed)
            .replace("%(total)s", total);
    }

}


class CreateJob extends Job {
    constructor(completed_document_ids, failed_document_ids, progress_data, set_key, total_counts, id_map_base_url) {
        super(completed_document_ids, failed_document_ids, progress_data, set_key, total_counts);
        this.id_map_base_url = id_map_base_url;

    }

    subjobs = ["total", "odt", "pdf", "create-cleanup"];

    on_load() {
        super.on_load();
        if (this.id_map_base_url) {
            // nogle id's kan være opstået mellem page-load og første websocket-besked
            // Hent alle ids med ajax fra et view
            fetch(this.id_map_base_url).then((response) => {
                response.json().then((data) => {
                    const completed_ids = data["completed_ids"];
                    for (let id in completed_ids) {
                        document_id_map[id] = completed_ids[id];
                        this.completed_document_ids.add(id)
                    }
                    const failed_ids = data["failed_ids"];
                    for (let id in failed_ids) {
                        document_id_map[id] = failed_ids[id];
                        this.failed_document_ids.add(id);
                    }

                    updateListIcons(
                        [
                            ...this.completed_document_ids,
                            ...this.failed_document_ids
                        ]
                    );
                });
            });
        }
    }

    on_message(data) {
        super.on_message(data);
        if (data["job_type"] === "create-cleanup") {
            this.complete(data);
        }
    }

    complete(data) {
        const completed = data["progress"][data["set_key"] + ":pdf:completed"];
        const failed = data["progress"][data["set_key"] + ":pdf:failed"];
        toast(
            gettext("Dokumentoprettelse gennemført"),
            gettext("%(completed)s oprettede, %(failed)s fejlede")
                .replace("%(completed)s", completed)
                .replace("%(failed)s", failed)
        );
    }

    update_documents(data) {
        const document_map = data["return_value"];
        const completed_ids = data["completed_ids"] || [];
        if (completed_ids.length) {
            for (let id of completed_ids) {
                if (document_map && id in document_map) {
                    document_id_map[id] = document_map[id];
                    this.completed_document_ids.add(id);
                }
            }
        }
        const failed_ids = data["failed_ids"] || [];
        if (failed_ids.length) {
            for (let id of failed_ids) {
                if (id in document_map) {
                    if (document_map && id in document_map) {
                        document_id_map[id] = document_map[id];
                        this.failed_document_ids.add(id);
                    }
                }
            }
        }

    }

}

class SendJob extends Job {
    subjobs = ["eboks"];

    on_message(data) {
        super.on_message(data);
        if (data["job_type"] === "eboks-cleanup") {
            this.complete(data);
        }
    }

    complete(data) {
        const pending = data["progress"][data["set_key"] + ":eboks:pending"];
        const completed = data["progress"][data["set_key"] + ":eboks:completed"];
        const failed = data["progress"][data["set_key"] + ":eboks:failed"];
        if (pending === 0) {
            toast(
                gettext("Eboks-afsendelse gennemført"),
                gettext("%(completed)s afsendte, %(failed)s fejlede")
                    .replace("%(completed)s", completed)
                    .replace("%(failed)s", failed)
            );
        }
    }

    update_documents(data) {
        const document_map = data["return_value"];
        const completed_ids = data["completed_ids"] || [];
        if (completed_ids.length) {
            for (let id of completed_ids) {
                if (data.job_type === "eboks") {
                    this.completed_document_ids.add(id);
                }
            }
        }
        const failed_ids = data["failed_ids"] || [];
        if (failed_ids.length) {
            for (let id of failed_ids) {
                if (id in document_map) {
                    if (data.job_type === "eboks") {
                        this.failed_send_document_ids.add(id);
                    }
                }
            }
        }
    }

    set_progress(job_type, pending, completed, failed) {
        if (job_type === "eboks" && eboks_progress_container.classList.contains("d-none")) {
            eboks_progress_container.classList.remove("d-none");
        }
        super.set_progress(job_type, pending, completed, failed);
    }
}


const create_job = new CreateJob(
    job_data["create"]["completed_document_ids"],
    job_data["create"]["failed_document_ids"],
    job_data["create"]["progress_data"],
    job_data["set_key"],
    job_data["create"]["total_counts"]
);

const send_job = new SendJob(
    job_data["send"]["completed_document_ids"],
    job_data["send"]["failed_document_ids"],
    job_data["send"]["progress_data"],
    job_data["set_key"],
    job_data["send"]["total_counts"]
);




if (job_data["recipient_ids"]) {
    // We have a batch that was generated by a job
    all_lines = job_data["recipient_ids"].split(",");
    setLines(filterAll(all_lines));
    reRenderList(0);
    create_job.on_load();
    send_job.on_load();

} else {
    // Batch was created elsewhere. Do not show creation progress
    all_lines = Array.from(create_job.completed_document_ids);
    setLines(filterAll(all_lines));
    reRenderList(0);
}




// Update progress with data from websocket
const jobSocket = new WebSocket(
    `${protocol}://${window.location.host}/documentbatch/${job_data.batch_pk}/ws`,
);
jobSocket.addEventListener("message", (e) => {
    const data = JSON.parse(e.data);

    if (data["type"] === "job.message") {

        create_job.on_message(data);
        send_job.on_message(data);

        const completed_ids = data["completed_ids"] || [];
        const failed_ids = data["failed_ids"] || [];

        if (completed_ids.length || failed_ids.length) {
            updateListIcons([...completed_ids, ...failed_ids]);
        }

    } else if (data["type"] === "model.message") {

        if (data["flow"]) {
            updateFlow(data["flow"]);
        }
        if (data["title"] !== undefined) {
            if (eboks_title_field) {
                eboks_title_field.value = data["title"];
                updateEboksTitleClass();
            }
        }
    }
});

function createListItem(value) {
    let line_display = list_item_prototype.cloneNode(true);
    line_display.classList.remove("d-none");
    line_display.removeAttribute("id");

    line_display.setAttribute("data-id", value);
    line_display.addEventListener("click", function() {

        let id = this.getAttribute("data-id");
        currently_selected_value = id;
        for (let child of this.parentElement.children) {
            child.classList.remove("active");
        }
        this.classList.add("active");
        const document_id = document_id_map[id];

        if (document_id) {
            renderer.src = renderer_base.replace("0", document_id);
            renderer.classList.add("d-none");
            renderer_placeholder.classList.add("d-none");
            renderer_loading.classList.remove("d-none");
        }
    });
    const label = line_display.querySelector(".list-item-text")
    label.textContent = value;

    updateListIcon(line_display, value);

    lines_display.append(line_display);
    return line_display;
}

function updateListItem(element, value, selected) {
    element.setAttribute("data-id", value);
    element.classList.toggle("active", selected);
    const text_element = element.querySelector(".list-item-text");
    text_element.textContent = value;
    updateListIcon(element, value);
}

function updateListIcon(container, value) {
    const create_icon_container = container.querySelector(".list-item-icon-container-create");
    const create_icon_status = create_icon_container.querySelector(".list-item-icon-status");
    create_job.update_listicon(value, create_icon_container, create_icon_status);

    const send_icon_container = container.querySelector(".list-item-icon-container-send");
    const send_icon_status = send_icon_container.querySelector(".list-item-icon-status");
    send_job.update_listicon(value, send_icon_container, send_icon_status);
}

function updateListIcons(ids) {
    let should_rerender = false;
    setLines(filterAll());
    for (let id of ids) {
        const element = document.querySelector(`[data-id="${id}"]`);
        if (element !== null) {
            if (filterOne(id)) {
                updateListIcon(element, id);
            } else {
                should_rerender = true;
            }
        } else if (filterOne(id)) {
            const line_index = findPrefixIndex(lines, id);
            if (line_index >= current_lines_first_index && (line_index-2) <= current_lines_last_index) {
                should_rerender = true;
            }
        }
    }
    if (should_rerender) {
        reRenderList(0, true);
    }
}



function filterAll() {
    let filtered_lines;
    switch (filter.value) {
        case "all":
            filtered_lines = all_lines;
            break;
        case "pending":
            filtered_lines = all_lines.filter(create_job.filter_pending.bind(create_job));
            break;
        case "completed":
            filtered_lines = all_lines.filter(create_job.filter_completed.bind(create_job));
            break;
        case "failed":
            filtered_lines = all_lines.filter(create_job.filter_failed.bind(create_job));
            break;
    }
    return filtered_lines;
}
function filterOne(id) {
    switch (filter.value) {
        case "all":
            return true;
        case "pending":
            return create_job.filter_pending(id);
        case "completed":
            return create_job.filter_completed(id);
        case "failed":
            return create_job.filter_failed(id);
    }
}


filter.addEventListener("change", () => {
    setLines(filterAll());
    reRenderList(0);
    search();
});



eboks_button.addEventListener("click", function() {
    const url = job_data["eboks_url"];

    eboks_progress_container.classList.remove("d-none")
    eboks_button.setAttribute("disabled", "disabled");
    status_display.innerText = "Sender til eBoks";
    hide_action_buttons();

    const data = new FormData();
    data.append("csrfmiddlewaretoken", document.querySelector("[name=csrfmiddlewaretoken]").value)
    fetch(url, {
        "method": "POST",
        "body": data
    }).then((response) => {
        response.json().then((data) => {
        });
    });
});


// Title update
const eboks_title_field = document.getElementById("eboks-title");
if (eboks_title_field) {
    eboks_title_field.addEventListener("change", () => {
        const data = new FormData();
        data.append("csrfmiddlewaretoken", document.querySelector("[name=csrfmiddlewaretoken]").value);
        data.append("eboks_title", eboks_title_field.value);
        updateEboksTitleClass(false);
        eboks_title_field.classList.add("updating");

        if (eboks_title_field.value) {
            title_popover.disable();
        } else {
            title_popover.enable();
        }
        fetch(eboks_title_field.getAttribute("data-url"), {
            "method": "POST",
            "body": data
        }).then(response => {
            eboks_title_field.classList.remove("updating");
        });
    });
    title_popover = new bootstrap.Popover(
        eboks_title_field,
        {
            trigger: "hover",
            content: eboks_title_field.getAttribute("data-required-message"),
        }
    )
    title_popover.toggleEnabled(!eboks_title_field.value);
    if (eboks_title_field.value) {
        title_popover.disable();
    } else {
        title_popover.enable();
    }
}
function updateEboksTitleClass() {
    if (eboks_title_field) {
        const required = ["submitted", "approved", "sending", "sent"].includes(batch_state);
        const readonly = ["approved", "sending", "sent"].includes(batch_state);
        const has_value = !!eboks_title_field.value;

        eboks_title_field.toggleAttribute("readonly", readonly);
        eboks_title_field.classList.toggle("is-invalid", required && !has_value);
        eboks_title_field.classList.toggle("is-valid", has_value);
    }
}


// Approval flow
const send_modal = new bootstrap.Modal('#eboks-confirm');
const submit_url = JSON.parse(document.getElementById("submit_url").textContent);
const approve_url = JSON.parse(document.getElementById("approve_url").textContent);
const user_pk = JSON.parse(document.getElementById("user_pk").textContent);

const action_container = document.getElementById("action");
const status_display = document.getElementById("status-display");
const button_container = document.getElementById("flow-buttons");
const back_button = document.getElementById("flow-back");
const forward_button = document.getElementById("flow-forward");

const submitters_list = document.getElementById("popover-content-submitters");
const approvers_list = document.getElementById("popover-content-approvers");
const senders_list = document.getElementById("popover-content-senders");

let forward_action;
let back_action;
let status_popover;
let back_popover;
let forward_popover;

const hidden_container = document.getElementById("secret-area");


const postSubmit = (level, revoke) => {
    const data = new FormData();
    data.append("csrfmiddlewaretoken", document.querySelector("[name=csrfmiddlewaretoken]").value);
    data.append(level, "1");
    if (revoke) {
        data.append("revoke", "1");
    }
    fetch(submit_url, {
        "method": "POST",
        "body": data
    });
}
const postApproval = (level, revoke) => {
    if (eboks_title_field) {
        if (!revoke && !eboks_title_field.value) {
            // Cannot approve when there is no title
            updateEboksTitleClass();
        } else {
            eboks_title_field.toggleAttribute("readonly", !revoke);
            const data = new FormData();
            data.append("csrfmiddlewaretoken", document.querySelector("[name=csrfmiddlewaretoken]").value);
            if (revoke) {
                data.append("revoke", "1");
            }
            fetch(approve_url, {
                "method": "POST",
                "body": data
            });
        }
    }
}


if (back_button) {
    const backHandler = () => {
        back_button.setAttribute("disabled", "disabled");
        switch (back_action) {
            case "revoke_approve":
                postApproval("approve", true);
                break;

            case "revoke_submit":
                postSubmit("submit_for_approval", true);
                break;
        }
    }
    back_button.addEventListener("click", backHandler);
    back_popover = new bootstrap.Popover(
        back_button,
        {
            trigger: "hover",
            content: "",
            title: "Tilbage",
        }
    )
    back_popover.disable();
}

if (forward_button) {
    const forwardHandler = () => {
        switch (forward_action) {
            case "send":
                send_modal.show();
                break;

            case "approve":
                postApproval("approve", false);
                break;

            case "submit":
                postSubmit("submit_for_approval", false);
                break;
        }
    }
    forward_button.addEventListener("click", forwardHandler);
    forward_popover = new bootstrap.Popover(
        forward_button,
        {
            trigger: "hover",
            content: "",
            title: "Frem",
        }
    )
    forward_popover.disable();
}


function hide_action_buttons() {
    if (button_container.parentElement !== hidden_container) {
        hidden_container.appendChild(button_container);
    }
}
function show_action_buttons() {
    if (button_container.parentElement !== action_container) {
        action_container.appendChild(button_container);
    }
}


function updateFlow(flow) {
    let popover_source = null;
    const can_submit = flow.can_submit_for_approval.indexOf(user_pk) !== -1;
    const can_approve = flow.can_approve.indexOf(user_pk) !== -1;
    const can_send = flow.can_send.indexOf(user_pk) !== -1
    let back_button_text = null;
    let forward_button_text = null;
    let status_display_text;
    forward_action = null;
    back_action = null;

    if (flow.sent) {
        status_display_text = gettext("Afsendt");
        hide_action_buttons();
        batch_state = "sent";

    } else if (flow.sending) {

        status_display_text = gettext("Afsender");
        hide_action_buttons();
        batch_state = "sending";

    } else if (flow.approved) {
        status_display_text = gettext("Klar til afsendelse");
        if (can_send) {
            forward_action = "send";
            forward_button_text = gettext("Begynd afsendelse");

        } else {
            popover_source = senders_list;
        }
        if (can_approve) {
            back_action = "revoke_approve";
            back_button_text = gettext("Annullér godkendelse");
        }
        batch_state = "approved";


    } else if (flow.submitted_for_approval) {
        status_display_text = gettext("Afventer godkendelse");
        if (can_approve) {
            forward_action = "approve";
            if (eboks_title_field && !eboks_title_field.value) {
                forward_button_text = gettext("Godkend - Mangler en eboks-titel");
            } else {
                forward_button_text = gettext("Godkend");
            }
        } else {
            popover_source = approvers_list;
        }

        if (can_submit) {
            back_action = "revoke_submit";
            back_button_text = gettext("Annullér anmodning om godkendelse");
        }
        batch_state = "submitted";


    } else if (flow.generating) {
        status_display_text = gettext("Opretter");
        batch_state = "generating";

    } else {
        status_display_text = gettext("Afventer anmodning om godkendelse");
        if (can_submit) {
            forward_action = "submit";
            forward_button_text = gettext("Anmod om godkendelse");
        } else {
            popover_source = submitters_list;
            if (can_approve) {
                if (eboks_title_field && !eboks_title_field.value) {
                    forward_button_text = gettext("Godkend - Mangler en eboks-titel");
                } else {
                    forward_button_text = gettext("Godkend");
                }
            }
        }
        batch_state = "created";
    }
    if (back_button) {
        back_button.toggleAttribute("disabled", back_action === null);
    }
    if (forward_button) {
        forward_button.toggleAttribute("disabled", forward_action === null);
    }
    if (status_display) {
        status_display.innerText = status_display_text;
        if (status_popover) {
            status_popover.dispose();
            status_popover = null;
        }
        if (popover_source) {
            status_popover = new bootstrap.Popover(
                status_display,
                {
                    trigger: "hover",
                    title: popover_source.getAttribute("data-title"),
                    html: true,
                    content: popover_source
                }
            )
        }
    }
    if (eboks_title_field) {
        updateEboksTitleClass();
    }
    if (back_popover) {
        if (back_button_text) {
            back_popover.enable();
            back_popover.setContent({".popover-body": back_button_text});
        } else {
            back_popover.disable();
        }
    }
    if (forward_popover) {
        if (forward_button_text) {
            forward_popover.enable();
            forward_popover.setContent({".popover-body": forward_button_text});
        } else {
            forward_popover.disable();
        }
    }
}

updateFlow(JSON.parse(document.getElementById("flow").textContent));

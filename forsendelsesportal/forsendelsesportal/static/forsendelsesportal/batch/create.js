const template_input = document.getElementById("id_template");
const tax_year_input = document.getElementById("id_tax_year");
const file_input = document.getElementById("id_csv_file");
const lines_input = document.getElementById("id_recipient_ids");
const recipient_check = /^\d{8,10}$/;
const renderer = document.getElementById("document-view");
const renderer_base = renderer.getAttribute("data-base");
const renderer_placeholder = document.getElementById("document-view-placeholder");
const renderer_loading = document.getElementById("document-view-loading");
let currently_selected_value;


renderer.addEventListener("load", () => {
    renderer.classList.remove("d-none");
    renderer_placeholder.classList.add("d-none");
    renderer_loading.classList.add("d-none");
});

file_input.addEventListener("change", () => {
    if (file_input.files.length > 0) {
        const file = file_input.files[0];
        reader = new FileReader();
        reader.addEventListener("load", () => {
            setLines(
                reader.result.split(/\r?\n/).filter(
                    (line) => (line.length > 0 && recipient_check.test(line))
                )
            );
            lines_input.value = lines.join(",");
            reRenderList(0);
        });
        reader.readAsText(file);
    }
});

for (let element of document.querySelectorAll("[data-required-message]")) {
    element.addEventListener("invalid", function () {
        this.setCustomValidity(this.getAttribute("data-required-message"));
    });
    element.addEventListener("change", function () {
        this.setCustomValidity("");
    });
}


function createListItem(value) {
    let line_display = document.createElement("button");
    line_display.setAttribute("type", "button");
    line_display.setAttribute("data-id", value);
    line_display.classList.add("list-group-item", "list-group-item-action");
    line_display.textContent = value;
    line_display.addEventListener("click", function() {
        const template_id = template_input.value;
        const tax_year = tax_year_input.value;
        let id = this.getAttribute("data-id");
        currently_selected_value = id;
        for (let child of this.parentElement.children) {
            child.classList.remove("active");
        }
        this.classList.add("active");

        if (template_id && tax_year) {
            let url = renderer_base.replace("0", template_id);
            url += `?recipient_id=${id}&tax_year=${tax_year}`;
            renderer.src = url;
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

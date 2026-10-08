const template_input = document.getElementById("id_template");
const tax_year_input = document.getElementById("id_tax_year");
const file_input = document.getElementById("id_csv_file");
const lines_input = document.getElementById("id_recipient_ids");
const lines_display = document.getElementById("recipient_id_list");
const recipient_check = /^\d{8,10}$/;
const renderer = document.getElementById("document-view");
const renderer_base = renderer.getAttribute("data-base");
const renderer_placeholder = document.getElementById("document-view-placeholder");
const renderer_loading = document.getElementById("document-view-loading");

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
            const lines = reader.result.split("\n").slice(0, 10);

            lines_input.value = lines.join(",");

            while (lines_display.lastChild) {
                lines_display.removeChild(lines_display.lastChild);
            }
            for (let line of lines) {
                if (line.length > 0 && recipient_check.test(line)) {
                    let line_display = document.createElement("button");
                    line_display.setAttribute("type", "button");
                    line_display.setAttribute("data-id", line);
                    line_display.classList.add("list-group-item", "list-group-item-action");
                    line_display.textContent = line;
                    line_display.addEventListener("click", function() {
                        const template_id = template_input.value;
                        const tax_year = tax_year_input.value;
                        if (template_id && tax_year) {
                            let id = this.getAttribute("data-id");
                            let url = renderer_base.replace("0", template_id);
                            url += `?recipient_id=${id}&tax_year=${tax_year}`;

                            renderer.src = url;
                            renderer.classList.add("d-none");
                            renderer_placeholder.classList.add("d-none");
                            renderer_loading.classList.remove("d-none");

                            for (let child of this.parentElement.children) {
                                child.classList.remove("active");
                            }
                            this.classList.add("active");
                        }
                    });
                    lines_display.append(line_display);
                }
            }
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

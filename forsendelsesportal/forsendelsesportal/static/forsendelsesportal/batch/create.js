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
        const reader = new FileReader();
        reader.addEventListener("load", () => {
            tax_year_input.readOnly = false;
            const years = new Set();
            let parsed_lines = reader.result.split(/\r?\n/).filter(
                (line) => (line.length > 0 && line.at(0) >= "0" && line.at(0) <= "9")
            );
            parsed_lines.forEach((line) => {
                if (line.includes(";")) {
                    years.add(line.split(";")[0])
                }
            })
            const recipient_ids = new Set(parsed_lines.map(
                (line) => line.includes(";") ? line.split(";")[1] : line
            ).filter(
                (line) => recipient_check.test(line)
            ));

            const years_list = Array.from(years).sort();

            if (years_list.length > 1) {
                modal(
                    gettext("Flere skatteår defineret"),
                    gettext("Den valgte csv-fil har flere end ét skatteår defineret (%(years)s)").replace("%(years)s", years_list.join(",")),
                    false,
                    true
                );
                return;
            } else if (years_list.length === 1) {
                const csv_year = years_list[0];
                const form_year = tax_year_input.value;
                if (csv_year !== form_year) {
                    if (form_year.length > 1) {
                        modal(
                            gettext("Forkert skatteår defineret"),
                            gettext("Den valgte csv-fil definerer skatteår %(csv_year)s, men skatteår %(form_year)s er valgt i formularen").replace("%(csv_year)s", csv_year).replace("%(form_year)s", form_year),
                            false,
                            true
                        );
                        return;
                    } else {
                        tax_year_input.value = csv_year;
                        tax_year_input.readOnly = true;
                    }
                }
            }
            setLines(Array.from(recipient_ids));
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


const data_fields = document.querySelectorAll("[data-use-in-preview='true']");


function createListItem(value) {
    let line_display = document.createElement("button");
    line_display.setAttribute("type", "button");
    line_display.setAttribute("data-id", value);
    line_display.classList.add("list-group-item", "list-group-item-action");
    line_display.textContent = value;
    line_display.addEventListener("click", function() {
        const template_id = template_input.value;
        currently_selected_value = this.getAttribute("data-id");
        for (let child of this.parentElement.children) {
            child.classList.remove("active");
        }
        this.classList.add("active");

        const values = {"recipient_id": currently_selected_value};
        let allRequiredPresent = true;
        for (let input of data_fields) {
            if (input.required && !input.value) {
                allRequiredPresent = false;
            }
            values[input.name] = input.value;
        }

        if (template_id && allRequiredPresent) {
            let url = renderer_base.replace("0", template_id);
            url += "?" + new URLSearchParams(values).toString();
            renderer.src = url.toString();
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

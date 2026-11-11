const lines_display = document.getElementById("recipient_id_list");
const search_field = document.getElementById("recipient-search");
let lines = [];
const elements_outside_border = 10;
let current_lines = []
let current_lines_first_index;
let current_lines_last_index;
let scrolling = false;
const list_offset = lines_display.offsetTop;

function setLines(l) {
    lines = l.sort();
    search_field.removeAttribute("disabled");
}

function reRenderList(index=0, keepScroll=false) {
    let keep_id = null;
    let keep_offset = 0;
    if (!index && keepScroll) {
        let h = lines_display.scrollTop;
        for (let child of lines_display.children) {
            h -= child.offsetHeight;
            if (h <= 0) {
                keep_id = child.getAttribute("data-id");
                keep_offset = h;
                index = findPrefixIndex(lines, keep_id);
                break;
            }
        }
    }

    while (lines_display.lastChild) {
        lines_display.removeChild(lines_display.lastChild);
    }
    if (lines.length === 0) {
        current_lines_first_index = 0;
        current_lines_last_index = 0;
        return;
    }
    // Hvilket liste-index vil vi lade repræsentere af det første element?
    current_lines_first_index = Math.max(0, index-elements_outside_border);

    // Index for sidste element. Vil blive opdateret om lidt.
    current_lines_last_index = current_lines_first_index;

    // Klip liste-elementer af som ligger før vores første element
    current_lines = lines.slice(current_lines_first_index);

    // Index i current_lines for det øverste synlige element
    const converted_index = index - current_lines_first_index;

    let indexed_element;
    let trailing_lines = 0;
    let accumulated_height_after_first_displayed = 0;
    for (let i=0; i<current_lines.length; i++) {
        // Begynd at oprette elementer
        let line = current_lines[i];  // Værdi i elementet
        let element = createListItem(line);
        if (i === converted_index) {
            // Første element som skal være synligt
            indexed_element = element;
        }
        current_lines_last_index++;
        if (accumulated_height_after_first_displayed > lines_display.getBoundingClientRect().height) {
            // Vi har nu oprettet elementer nedenfor det synlige område,
            trailing_lines++;
            if (trailing_lines > (2*elements_outside_border) - converted_index) {
                // Opret ikke flere elementer; current_lines_last_index vokser ikke mere
                break;
            }
        }
        if (i >= converted_index) {
            accumulated_height_after_first_displayed += element.offsetHeight;
        }
    }

    current_lines = lines.slice(0, current_lines_last_index - current_lines_first_index + 1);
    scrolling = true;

    if (indexed_element) {
        let fudge = 0;
        if (keepScroll) {
            fudge = keep_offset + indexed_element.offsetHeight - 1;
        }

        lines_display.scrollTo(0, indexed_element.offsetTop - list_offset + fudge);
    }
    return indexed_element;
}

lines_display.addEventListener("scroll", (event) => {
    if (scrolling) {
        // Scroll by code
        scrolling = false;
    } else {
        // Scroll by user
        let elements_before = 0;
        const lines_display_top = lines_display.getBoundingClientRect().top;
        for (let element of lines_display.childNodes) {
            if (element.getBoundingClientRect().top < lines_display_top) {
                elements_before++;
            } else {
                break;
            }
        }
        // Der er nu elements_before elementer før det første helt synlige element

        while (elements_before < elements_outside_border) {
            // Ikke nok elementer i toppen - tag det nederste, udfyld med data, og læg til i toppen
            if (current_lines_first_index > 0) {
                current_lines_last_index--;
                current_lines_first_index--;
                const value = lines[current_lines_first_index];
                current_lines.pop()
                current_lines.unshift(value);
                const element = lines_display.lastChild;
                updateListItem(element, value, value===currently_selected_value);
                lines_display.insertBefore(element, lines_display.firstChild);
                elements_before++;
            } else {
                break;
            }

        }

        while (elements_before > elements_outside_border) {
            // For mange elementer i toppen - tag den øverste, udfyld med data, og læg det ned i bunden
            if (current_lines_last_index + 1 < lines.length) {
                current_lines_last_index++;
                current_lines_first_index++;
                const value = lines[current_lines_last_index];
                current_lines.shift()
                current_lines.push(value);
                const element = lines_display.firstChild;
                updateListItem(element, value, value===currently_selected_value);
                lines_display.appendChild(element);
                elements_before--;
            } else {
                break;
            }
        }
    }
});

function search(event) {
    const searched_id = search_field.value;
    if (searched_id.length > 0) {
        const index = findPrefixIndex(lines, searched_id);
        if (index !== -1) {
            const element = reRenderList(index);
            if (element && event && event.key === "Enter") {
                event.preventDefault();
                event.stopPropagation();
                element.click();
            }
        }
    }
}

search_field.addEventListener("keyup", (event) => {
    search(event);
});

search_field.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
        event.preventDefault();
        event.stopPropagation();
    }
});


function findPrefixIndex(arr, prefix) {
    let lower_bound = 0, upper_bound = arr.length;
    while (lower_bound < upper_bound) {
        const midpoint = (lower_bound + upper_bound) >>> 1;
        if (arr[midpoint] < prefix) {
            lower_bound = midpoint + 1;
        } else {
            upper_bound = midpoint;
        }
    }
    return lower_bound < arr.length && arr[lower_bound].startsWith(prefix) ? lower_bound : -1;
}

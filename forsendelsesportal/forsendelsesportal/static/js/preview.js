document.addEventListener("DOMContentLoaded", () => {
    console.log("loaded")
    const form = document.getElementById("preview-fields");
    const preset_url = form.getAttribute("data-preset-url");
    const csrf_token = form.querySelector("[name=csrfmiddlewaretoken]");
    const eskat_recipient_id = form.querySelector("[name=eskat]");
    console.log("setup listener for ", eskat_recipient_id)
    eskat_recipient_id.addEventListener("change", async () => {
        console.log("changed", eskat_recipient_id.value)
        if (eskat_recipient_id.value) {
            const formdata = new FormData();
            formdata.append("csrfmiddlewaretoken", csrf_token.value);
            formdata.append("eskat_recipient_id", eskat_recipient_id.value);
            const response = await fetch(
                preset_url,
                {
                    method: "POST",
                    body: formdata,
                }
            );
            if (response.ok) {
                const response_data = await response.json();
                for (let key in response_data) {
                    let field = form.querySelector("[name=" + key + "]");
                    if (field) {
                        field.value = response_data[key];
                    }
                }
            } else {
                const response_data = await response.json();
                if (response_data) {
                    console.log(response_data)
                    modal_error(response_data["error"], response_data["cause"])
                }
            }
        } else {
            for (let field of form.querySelectorAll("input:not([name=eskat],[name=csrfmiddlewaretoken])")) {
                field.value = "";
            }
        }
    });
});

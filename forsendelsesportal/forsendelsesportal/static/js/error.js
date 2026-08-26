let error_modal;
let error_modal_message;
let error_modal_details;

document.addEventListener("DOMContentLoaded", () => {
    error_modal = new bootstrap.Modal(document.getElementById("error-modal"), {});
    error_modal_message = document.getElementById("error-modal-message");
    error_modal_details = document.getElementById("error-modal-details");
});
function modal_error(message, details) {
    if (error_modal && error_modal_message) {
        error_modal_message.textContent = message;
        if (error_modal_details) {
            error_modal_details.textContent = details || "";
            error_modal_details.classList.toggle("d-none", !details);
        }
        error_modal.show();
    }
}



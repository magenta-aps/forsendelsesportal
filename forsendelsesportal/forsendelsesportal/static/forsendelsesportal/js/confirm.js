const confirm_modal = (() => {
    const confirmModal = document.getElementById('confirm-modal');
    const confirmModalObject = new bootstrap.Modal(confirmModal, {});
    const confirmTitle = document.getElementById("confirm-title");
    const confirmBody = document.getElementById("confirm-body");
    const confirmOk = document.getElementById("confirm-ok");
    const confirmCancel = document.getElementById("confirm-cancel");
    let okHandler = null;
    let cancelHandler = null;

    confirmModal.addEventListener("hidden.bs.modal", (event) => {
        if (cancelHandler) {
            okHandler = null;
            cancelHandler();
            cancelHandler = null;
        }
    });
    confirmOk.addEventListener("click", () => {
        if (okHandler) {
            cancelHandler = null;
            okHandler();
            okHandler = null;
        }
    });

    function confirm_modal(title, body, hideOk, hideCancel) {
        return new Promise((resolve) => {
            confirmTitle.textContent = title;
            confirmBody.textContent = body;
            confirmOk.classList.toggle("d-none", hideOk);
            confirmCancel.classList.toggle("d-none", hideCancel);
            okHandler = () => {
                resolve(true);
                confirmModalObject.hide();
            };
            cancelHandler = () => {
                resolve(false);
                confirmModalObject.hide();
            };
            confirmModalObject.show();
        });
    }
    return confirm_modal;

})();


(() => {
    for (let element of document.querySelectorAll("[data-confirm-event]")) {
        const eventType = element.getAttribute("data-confirm-event");
        const title = element.getAttribute("data-confirm-title");
        const body = element.getAttribute("data-confirm-body");
        const blockOk = element.getAttribute("data-confirm-block");
        const hideOk = element.getAttribute("data-confirm-hide-ok");
        const hideCancel = element.getAttribute("data-confirm-hide-cancel");

        const handler = (event) => {
            event.preventDefault();
            element.removeEventListener(eventType, handler);
            confirm_modal(title, body, hideOk, hideCancel).then((confirmed) => {
                if (confirmed && !blockOk) {
                    element.dispatchEvent(new Event(eventType, {bubbles:true, cancelable:true}));
                }
            }).finally(() => {
                element.addEventListener(eventType, handler);
            });
        };

        element.addEventListener(eventType, handler);
    }
})();

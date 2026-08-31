const confirm_modal = (() => {
    const confirmModal = document.getElementById('confirm-modal');
    const confirmModalObject = new bootstrap.Modal(confirmModal, {});
    const confirmTitle = document.getElementById("confirm-title");
    const confirmBody = document.getElementById("confirm-body");
    const confirmOk = document.getElementById("confirm-ok");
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

    function confirm_modal(title, body) {
        return new Promise((resolve) => {
            confirmTitle.textContent = title;
            confirmBody.textContent = body;
            okHandler = () => {
                resolve(true);
            };
            cancelHandler = () => {
                resolve(false);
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

        const handler = (event) => {
            event.preventDefault();
            element.removeEventListener(eventType, handler);
            confirm_modal(title, body).then((confirmed) => {
                if (confirmed) {
                    element.dispatchEvent(new Event(eventType, {bubbles:true, cancelable:true}));
                }
            }).finally(() => {
                element.addEventListener(eventType, handler);
            });
        };

        element.addEventListener(eventType, handler);
    }
})();

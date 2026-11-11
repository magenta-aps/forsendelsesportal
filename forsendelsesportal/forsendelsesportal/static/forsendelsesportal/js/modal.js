const modal = (() => {
    const modal = document.getElementById('modal');
    const modalObject = new bootstrap.Modal(modal, {});
    const modalTitle = document.getElementById("modal-title");
    const modalBody = document.getElementById("modal-body");
    const modalOk = document.getElementById("modal-ok");
    const modalCancel = document.getElementById("modal-cancel");
    let okHandler = null;
    let cancelHandler = null;

    modal.addEventListener("hidden.bs.modal", (event) => {
        if (cancelHandler) {
            okHandler = null;
            cancelHandler();
            cancelHandler = null;
        }
    });
    modalOk.addEventListener("click", () => {
        if (okHandler) {
            cancelHandler = null;
            okHandler();
            okHandler = null;
        }
    });

    return function(title, body, hideOk, hideCancel) {
        return new Promise((resolve) => {
            modalTitle.textContent = title;
            modalBody.textContent = body;
            modalOk.classList.toggle("d-none", hideOk);
            modalCancel.classList.toggle("d-none", hideCancel);
            okHandler = () => {
                resolve(true);
                modalObject.hide();
            };
            cancelHandler = () => {
                resolve(false);
                modalObject.hide();
            };
            modalObject.show();
        });
    }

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
            modal(title, body, hideOk, hideCancel).then((confirmed) => {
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

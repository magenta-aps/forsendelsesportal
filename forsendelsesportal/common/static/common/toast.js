const toast = (() => {
    const toast_prototype = document.getElementById("toast-prototype");
    const toast_container = document.getElementById("toast-container");
    return function(message_title, message_string) {
        const toast = toast_prototype.cloneNode(true);
        toast.removeAttribute("id");
        toast.querySelector(".toast-header-text").textContent = message_title;
        toast.querySelector(".toast-body").textContent = message_string;
        toast_container.appendChild(toast);
        bootstrap.Toast.getOrCreateInstance(toast).show();
    };
})();

const toast_messages = document.getElementById("toast-messages");
if (toast_messages) {
    for (let child of toast_messages.children) {
        toast("", child.textContent);
    }
}

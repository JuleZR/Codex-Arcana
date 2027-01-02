document.addEventListener("DOMContentLoaded", () => {
    const preview = document.getElementById("source-preview");
    const icon = document.getElementById("id_icon");
    const color = document.getElementById("id_hex_color");
    const picker = document.getElementById("source-picker");
    const clear = document.getElementById("icon-clear_id");
    if (!preview || !icon || !color || !picker) return;

    let upload;
    function updateIcon() {
        if (upload) URL.revokeObjectURL(upload);
        upload = icon.files[0] && URL.createObjectURL(icon.files[0]);
        const url = clear?.checked ? "" : upload || preview.dataset.icon;
        preview.style.display = url ? "inline-block" : "none";
        preview.style.mask = url ? `url("${url}") center / contain no-repeat` : "";
    }

    preview.style.width = preview.style.height = "48px";
    function updateColor() {
        if (!/^#[0-9a-f]{6}$/i.test(color.value)) return;
        picker.value = color.value;
        preview.style.backgroundColor = color.value;
    }
    color.addEventListener("input", updateColor);
    picker.addEventListener("input", () => {
        color.value = picker.value.toUpperCase();
        preview.style.backgroundColor = picker.value;
    });
    updateColor();
    icon.addEventListener("change", updateIcon);
    clear?.addEventListener("change", updateIcon);
    updateIcon();
});

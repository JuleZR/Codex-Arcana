import { renderJournalMarkdown } from './charsheet/journal_markdown.js';

const region = document.querySelector('.dashboard_announcements');
const editor = region?.querySelector('.announcement_editor');
const form = editor?.querySelector('[data-announcement-form]');
const createUrl = form?.action;
const reader = region ? document.createElement('dialog') : null;
let activeToggle;

if (reader) {
  reader.id = 'announcement-reader';
  reader.className = 'announcement_reader';
  reader.setAttribute('aria-labelledby', 'announcement-reader-title');
  reader.innerHTML = '<header class="announcement_reader_header">'
    + '<h2 id="announcement-reader-title">Nachricht</h2>'
    + '<button type="button" class="announcement_icon" aria-label="Schließen" title="Schließen">&times;</button>'
    + '</header><div class="announcement_reader_body"></div>';
  document.body.appendChild(reader);
  const closeReader = () => {
    reader.close();
    activeToggle?.setAttribute('aria-expanded', 'false');
    activeToggle?.focus();
  };
  reader.querySelector('button').addEventListener('click', closeReader);
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && reader.open && !editor?.open) {
      event.preventDefault();
      closeReader();
    }
  });
  enableDialogDrag(reader);
}

if (editor) enableDialogDrag(editor, window.matchMedia('(max-width: 840px)'));

function resetDialogPosition(dialog) {
  dialog.style.removeProperty('left');
  dialog.style.removeProperty('top');
  dialog.style.removeProperty('margin');
}

function enableDialogDrag(dialog, disabledOn) {
  const header = dialog.querySelector('header');
  let drag;
  const moveDialog = (left, top) => {
    dialog.style.margin = '0';
    dialog.style.left = `${Math.max(12, Math.min(left, window.innerWidth - dialog.offsetWidth - 12))}px`;
    dialog.style.top = `${Math.max(12, Math.min(top, window.innerHeight - dialog.offsetHeight - 12))}px`;
  };
  header.addEventListener('pointerdown', (event) => {
    if (disabledOn?.matches || event.button !== 0 || event.target.closest('button')) return;
    const rect = dialog.getBoundingClientRect();
    drag = { x: event.clientX - rect.left, y: event.clientY - rect.top };
    header.setPointerCapture(event.pointerId);
    moveDialog(rect.left, rect.top);
    event.preventDefault();
  });
  header.addEventListener('pointermove', (event) => {
    if (drag) moveDialog(event.clientX - drag.x, event.clientY - drag.y);
  });
  header.addEventListener('lostpointercapture', () => { drag = null; });
  header.addEventListener('pointerup', (event) => {
    if (header.hasPointerCapture(event.pointerId)) header.releasePointerCapture(event.pointerId);
  });
  window.addEventListener('resize', () => {
    if (!dialog.open || !dialog.style.left) return;
    if (disabledOn?.matches) {
      drag = null;
      resetDialogPosition(dialog);
      return;
    }
    const rect = dialog.getBoundingClientRect();
    moveDialog(rect.left, rect.top);
  });
}

region?.querySelectorAll('[data-announcement]').forEach((toast) => {
  const body = toast.querySelector('[data-announcement-body]');
  const preview = toast.querySelector('[data-announcement-preview]');
  body.innerHTML = renderJournalMarkdown(toast.querySelector('[data-announcement-source]').textContent);
  // Preserve safe Markdown formatting, including bold titles, when collapsed.
  preview.replaceChildren(...body.cloneNode(true).childNodes);
  const toggle = toast.querySelector('[data-announcement-toggle]');
  const updateToggle = () => {
    toggle.hidden = preview.scrollHeight <= preview.clientHeight
      && preview.scrollWidth <= preview.clientWidth;
  };
  new ResizeObserver(updateToggle).observe(preview);
  document.fonts.ready.then(updateToggle);
  toggle.setAttribute('aria-controls', reader.id);
  toggle.setAttribute('aria-haspopup', 'dialog');
  toggle.addEventListener('click', () => {
    activeToggle?.setAttribute('aria-expanded', 'false');
    activeToggle = toggle;
    toggle.setAttribute('aria-expanded', 'true');
    reader.className = `announcement_reader ${Array.from(toast.classList).find((name) => name.startsWith('announcement--')) || ''}`;
    const created = toast.querySelector('.announcement_metadata time');
    const readerDate = created.cloneNode(true);
    readerDate.className = 'announcement_reader_date';
    reader.querySelector('#announcement-reader-title').textContent =
      body.querySelector('h1, h2, h3, h4, h5, h6')?.textContent.trim() || 'Nachricht';
    reader.querySelector('.announcement_reader_body').replaceChildren(...body.cloneNode(true).childNodes, readerDate);
    resetDialogPosition(reader);
    if (!reader.open) reader.show();
    reader.querySelector('button').focus();
  });
});

const strip = region?.querySelector('.dashboard_announcements_scroll');
if (strip && strip.childElementCount > 1) {
  const position = document.createElement('span');
  position.className = 'announcement_position';
  position.setAttribute('role', 'status');
  strip.after(position);

  function updatePosition() {
    const count = strip.childElementCount;
    const range = strip.scrollWidth - strip.clientWidth;
    const progress = range > 0 ? Math.min(1, Math.max(0, strip.scrollLeft / range)) : 0;
    const current = 1 + Math.round(progress * (count - 1));
    const label = count > 1 ? `Mitteilung ${current} von ${count}` : '';
    if (position.textContent !== label) position.textContent = label;
  }

  strip.addEventListener('scroll', updatePosition, { passive: true });
  new ResizeObserver(updatePosition).observe(strip);
  new MutationObserver(updatePosition).observe(strip, { childList: true });
  updatePosition();
}

// Expire locally too, without polling the server or keeping a timer per toast.
let expiryTimer;
function expireAnnouncements() {
  clearTimeout(expiryTimer);
  let next = Infinity;
  region?.querySelectorAll('[data-expires]').forEach((toast) => {
    const remaining = Date.parse(toast.dataset.expires) - Date.now();
    if (remaining <= 0) toast.remove();
    else next = Math.min(next, remaining);
  });
  if (Number.isFinite(next)) expiryTimer = setTimeout(expireAnnouncements, Math.min(next + 50, 2147483647));
}
expireAnnouncements();
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) expireAnnouncements();
});

function openAnnouncementEditor(editButton = null) {
  form.reset();
  form.action = editButton ? editButton.dataset.editAnnouncement : createUrl;
  editor.querySelector('[data-announcement-error]').hidden = true;
  editor.querySelector('#announcement-editor-title').textContent = editButton
    ? 'Nachricht bearbeiten' : 'Nachricht erstellen';
  form.querySelector('[type="submit"]').textContent = editButton
    ? 'Speichern' : 'Für alle veröffentlichen';
  if (editButton) {
    const toast = editButton.closest('[data-announcement]');
    form.elements.kind.value = editButton.dataset.kind;
    form.elements.urgency.value = editButton.dataset.urgency;
    form.elements.sort_order.value = toast.dataset.sortOrder;
    form.elements.text.value = toast.querySelector('[data-announcement-source]').textContent;
    if (toast.dataset.expires) {
      const expiry = new Date(toast.dataset.expires);
      const localTime = new Date(expiry.getTime() - expiry.getTimezoneOffset() * 60000);
      form.elements.expires_at.value = localTime.toISOString().slice(0, 19);
    }
  }
  updatePreview();
  resetDialogPosition(editor);
  editor.showModal();
}

region?.querySelector('[data-announcement-open]')?.addEventListener('click', () => openAnnouncementEditor());
region?.querySelectorAll('[data-edit-announcement]').forEach((button) => {
  button.addEventListener('click', () => openAnnouncementEditor(button));
});
editor?.querySelector('[data-announcement-close]')?.addEventListener('click', () => editor.close());

// Keep the native selects as the form values, including reset and edit defaults.
function setupChoice(select) {
  const field = select.parentElement;
  const label = select.labels[0];
  const button = document.createElement('button');
  const list = document.createElement('span');
  button.type = 'button';
  button.className = 'announcement_trigger';
  button.id = label.htmlFor = select.id + '-trigger';
  list.id = select.id + '-list';
  list.className = 'announcement_options';
  list.setAttribute('role', 'listbox');
  list.setAttribute('aria-label', label.textContent);
  button.setAttribute('aria-haspopup', 'listbox');
  button.setAttribute('aria-controls', list.id);
  select.hidden = true;
  field.append(button, list);

  function close() {
    list.hidden = true;
    button.setAttribute('aria-expanded', 'false');
  }
  function open() {
    list.hidden = false;
    button.setAttribute('aria-expanded', 'true');
    list.children[select.selectedIndex].focus();
  }
  function choose(index) {
    select.selectedIndex = index;
    select.dispatchEvent(new Event('input', { bubbles: true }));
    close();
    button.focus();
  }
  for (const option of select.options) {
    const item = document.createElement('span');
    item.setAttribute('role', 'option');
    item.tabIndex = -1;
    const icon = field.querySelector('svg').cloneNode(true);
    if (select.name === 'kind') {
      icon.querySelector('use').setAttribute('href', '#announcement-icon-' + option.value);
    } else {
      item.className = 'announcement--' + option.value;
    }
    item.append(icon, option.text);
    item.addEventListener('click', () => choose(option.index));
    list.append(item);
  }
  close();
  button.addEventListener('mousedown', (event) => {
    if (!list.hidden) event.preventDefault();
  });
  button.addEventListener('click', () => list.hidden ? open() : close());
  document.addEventListener('pointerdown', (event) => {
    if (!list.hidden && !field.contains(event.target)) close();
  });
  field.addEventListener('focusout', (event) => {
    if (event.relatedTarget && !field.contains(event.relatedTarget)) close();
  });
  field.addEventListener('keydown', (event) => {
    const index = Array.prototype.indexOf.call(list.children, event.target);
    if (list.hidden && !['ArrowDown', 'ArrowUp'].includes(event.key)) return;
    const last = list.childElementCount - 1;
    switch (event.key) {
      case 'Escape': close(); button.focus(); break;
      case 'Enter':
      case ' ':
        if (index < 0) return;
        choose(index);
        break;
      case 'Home': list.firstElementChild.focus(); break;
      case 'End': list.lastElementChild.focus(); break;
      case 'ArrowDown':
      case 'ArrowUp':
        if (index < 0) open();
        else {
          const next = index + (event.key === 'ArrowDown' ? 1 : -1);
          list.children[Math.max(0, Math.min(last, next))].focus();
        }
        break;
      default: return;
    }
    event.preventDefault();
  });
  editor.addEventListener('close', close);
  return () => {
    const text = select.selectedOptions[0].text;
    button.textContent = text;
    button.setAttribute('aria-label', label.textContent + ' – ' + text);
    for (const option of select.options) {
      list.children[option.index].setAttribute('aria-selected', String(option.selected));
    }
  };
}
const choices = Array.from(editor?.querySelectorAll('.announcement_choice select') || [], setupChoice);

function updatePreview() {
  const live = editor.querySelector('[data-announcement-live]');
  const urgency = `announcement--${form.elements.urgency.value}`;
  editor.querySelector('.announcement_settings').className = `announcement_settings ${urgency}`;
  live.className = `announcement announcement_live ${urgency}`;
  choices.forEach((sync) => sync());
  editor.querySelectorAll('.announcement_choice > .announcement_kind use, .announcement_live use').forEach((icon) => {
    icon.setAttribute('href', `#announcement-icon-${form.elements.kind.value}`);
  });
  live.querySelector('[data-live-text]').innerHTML = renderJournalMarkdown(form.elements.text.value);
}
form?.addEventListener('input', updatePreview);

async function submitForm(target, data) {
  const response = await fetch(target.action, {
    method: 'POST', body: data, credentials: 'same-origin',
    headers: { 'X-CSRFToken': data.get('csrfmiddlewaretoken') },
  });
  if (!response.ok) {
    const result = await response.json().catch(() => null);
    throw new Error(result?.errors
      ? Object.values(result.errors).flat().join(' ')
      : 'Die Nachricht konnte nicht gespeichert oder gelöscht werden. Bitte erneut versuchen.');
  }
}

form?.addEventListener('submit', async (event) => {
  event.preventDefault();
  const error = editor.querySelector('[data-announcement-error]');
  const button = form.querySelector('[type="submit"]');
  error.hidden = true;
  button.disabled = true;
  try {
    const data = new FormData(form);
    const localExpiry = data.get('expires_at');
    if (localExpiry) data.set('expires_at', new Date(localExpiry).toISOString());
    await submitForm(form, data);
    window.location.reload();
  } catch (failure) {
    error.textContent = failure.message;
    error.hidden = false;
    button.disabled = false;
  }
});

region?.querySelectorAll('[data-delete-announcement]').forEach((deleteForm) => {
  deleteForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    const button = deleteForm.querySelector('[type="submit"]');
    button.disabled = true;
    try {
      await submitForm(deleteForm, new FormData(deleteForm));
      deleteForm.closest('[data-announcement]').remove();
    } catch (failure) {
      button.disabled = false;
      window.alert(failure.message);
    }
  });
});

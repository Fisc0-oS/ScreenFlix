import { createUser, deleteUser, getUsers, requireUser } from "./api.js";
import { renderNav, escapeHtml, formatRelativeDate, showToast } from "./ui.js";

function userRowHtml(u, currentUserId) {
  const canDelete = u.role !== "admin";
  return `
    <div class="glass-panel rounded-lg px-4 py-3 flex items-center justify-between gap-3">
      <div class="min-w-0">
        <p class="font-body-md text-body-md font-medium truncate">
          ${escapeHtml(u.username)}
          ${u.id === currentUserId ? '<span class="font-label-sm text-label-sm text-on-surface-variant ml-1">(you)</span>' : ""}
        </p>
        <p class="font-label-sm text-label-sm uppercase text-on-surface-variant">${escapeHtml(u.role)} &middot; created ${formatRelativeDate(u.created_at)}</p>
      </div>
      ${canDelete
        ? `<button type="button" data-id="${u.id}" class="delete-user-btn btn-danger-ghost px-3 py-2 shrink-0">
            <span class="material-symbols-outlined text-[18px]">delete</span>
          </button>`
        : ""}
    </div>`;
}

async function refreshUsers(currentUserId) {
  const list = document.getElementById("users-list");
  try {
    const data = await getUsers();
    list.innerHTML = data.items.map((u) => userRowHtml(u, currentUserId)).join("");
    list.querySelectorAll(".delete-user-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!window.confirm("Delete this user? Their session will be logged out immediately.")) return;
        try {
          await deleteUser(btn.dataset.id);
          showToast("User deleted");
          refreshUsers(currentUserId);
        } catch (err) {
          showToast(`Delete failed: ${err.message}`, { variant: "error" });
        }
      });
    });
  } catch (err) {
    showToast(`Couldn't load users: ${err.message}`, { variant: "error" });
  }
}

async function init() {
  const user = await requireUser();
  if (!user) return; // already redirecting to /login
  if (user.role !== "admin") {
    window.location.href = "/";
    return;
  }

  renderNav({ active: null, user });

  document.getElementById("create-user-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const username = document.getElementById("new-username-input").value.trim();
    const password = document.getElementById("new-password-input").value;
    try {
      await createUser(username, password);
      document.getElementById("new-username-input").value = "";
      document.getElementById("new-password-input").value = "";
      showToast("Viewer account created");
      refreshUsers(user.id);
    } catch (err) {
      showToast(`Couldn't create user: ${err.message}`, { variant: "error" });
    }
  });

  refreshUsers(user.id);
}

init();

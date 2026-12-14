/* BriefReady frontend: plain JavaScript, no build step. */
const $ = (sel) => document.querySelector(sel);
const money = (n) => Number(n || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const split = (text) => (text || "").split("\n").map((line) => line.trim()).filter(Boolean);
const stat = (label, value) => `<div class="stat"><span>${esc(value)}</span>${esc(label)}</div>`;
const taskBody = (t) => ({
  title: t.title, description: t.description, priority: t.priority, status: t.status,
  parent_id: t.parent_id, start_date: t.start_date, due_date: t.due_date, est_hours: t.est_hours,
});

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

function toast(message) {
  const box = $("#toast");
  box.textContent = message;
  box.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (box.hidden = true), 3000);
}

// Wraps event handlers so any error shows as a message instead of breaking the page.
const run = (fn) => async (...args) => {
  try {
    await fn(...args);
  } catch (err) {
    toast(err.message);
  }
};

async function api(path, { method = "GET", body, guest = false } = {}) {
  const token = localStorage.getItem("token") || "";
  const res = await fetch(`/api${path}`, {
    method,
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && !guest) {
    localStorage.removeItem("token");
    location.hash = "#/login";
    throw new Error("Please log in again");
  }
  if (!res.ok) {
    throw new Error(typeof data.detail === "string" ? data.detail : "Please check the form fields");
  }
  return data;
}

// Turns a form into an object. Empty fields become null; number fields become numbers.
function formData(form) {
  const data = {};
  for (const el of form.elements) {
    if (!el.name) continue;
    let value = el.value === "" ? null : el.value;
    if (value !== null && (el.type === "number" || el.dataset.int !== undefined)) {
      value = Number(value);
    }
    data[el.name] = value;
  }
  return data;
}

// ---------- Routing ----------

const routes = {
  "#/dashboard": showDashboard,
  "#/clients": showClients,
  "#/projects": showProjects,
  "#/profile": showProfile,
};

async function route() {
  if (!localStorage.getItem("token")) return showLogin();
  buildNav();
  const hash = location.hash || "#/dashboard";
  const projectMatch = hash.match(/^#\/projects\/(\d+)$/);
  try {
    if (projectMatch) return await showProject(projectMatch[1]);
    await (routes[hash] || showDashboard)();
  } catch (err) {
    if (localStorage.getItem("token")) $("#app").innerHTML = `<p class="error">${esc(err.message)}</p>`;
  }
}

function buildNav() {
  const links = [["#/dashboard", "Dashboard"], ["#/clients", "Clients"], ["#/projects", "Projects"], ["#/profile", "Profile"]];
  $("#nav").innerHTML = links.map(([href, text]) => `<a href="${href}">${text}</a>`).join("") +
    `<a href="#" id="logout">Log out</a>`;
  $("#logout").onclick = (e) => {
    e.preventDefault();
    localStorage.removeItem("token");
    location.hash = "#/login";
    route();
  };
}

// ---------- Login and sign-up ----------

function showLogin(signup = false) {
  $("#nav").innerHTML = "";
  $("#app").innerHTML = `
    <section class="card narrow">
      <h2>${signup ? "Create account" : "Log in"}</h2>
      <form id="auth">
        ${signup ? `<input name="name" placeholder="Your name" required>` : ""}
        <input name="email" type="email" placeholder="Email" required>
        <input name="password" type="password" placeholder="Password (min 6 characters)" required>
        <button>${signup ? "Sign up" : "Log in"}</button>
      </form>
      <p><a href="#" id="toggle">${signup ? "Have an account? Log in" : "New here? Sign up"}</a></p>
    </section>`;
  $("#toggle").onclick = (e) => {
    e.preventDefault();
    showLogin(!signup);
  };
  $("#auth").onsubmit = run(async (e) => {
    e.preventDefault();
    const data = await api(signup ? "/register" : "/login", { method: "POST", body: formData(e.target), guest: true });
    localStorage.setItem("token", data.token);
    location.hash = "#/dashboard";
    route();
  });
}

// ---------- Dashboard ----------

async function showDashboard() {
  const d = await api("/dashboard");
  $("#app").innerHTML = `
    <h2>Dashboard</h2>
    <div class="stats">
      ${stat("Active projects", d.active_projects)}
      ${stat("Completed", d.completed_projects)}
      ${stat("Open tasks", d.pending_tasks)}
      ${stat("Outstanding", money(d.outstanding))}
      ${stat("Overdue payments", d.overdue_count)}
    </div>
    <div class="grid">
      <section class="card">
        <h3>Upcoming deadlines</h3>
        ${d.upcoming_deadlines.length
          ? `<ul>${d.upcoming_deadlines.map((p) => `<li><a href="#/projects/${p.id}">${esc(p.title)}</a> - ${esc(p.deadline)}</li>`).join("")}</ul>`
          : "<p>No upcoming deadlines.</p>"}
      </section>
      <section class="card">
        <h3>Task status</h3>
        <canvas id="chart"></canvas>
      </section>
    </div>`;
  if (window.Chart) {
    new Chart($("#chart"), {
      type: "doughnut",
      data: {
        labels: ["❌ To do", "❌ Doing", "✅ Done"],
        datasets: [{
          data: [
            d.task_status.todo,
            d.task_status.doing,
            d.task_status.done
          ],
          backgroundColor: ["#ef4444", "#f59e0b", "#22c55e"]
        }],
      },
      options: {
        responsive: true,
        plugins: {
          legend: {
            position: "bottom"
          }
        }
      }
    });
  }
}

// ---------- Clients ----------

async function showClients() {
  const clients = await api("/clients");
  $("#app").innerHTML = `
    <h2>Clients</h2>
    <section class="card">
      <h3 id="client-title">Add a client</h3>
      <form id="client-form" class="inline">
        <input type="hidden" name="cid">
        <input name="name" placeholder="Name" required>
        <input name="company" placeholder="Company">
        <input name="email" type="email" placeholder="Email">
        <input name="phone" placeholder="Phone">
        <button>Save</button>
        <button type="button" id="client-clear" class="secondary">Clear</button>
      </form>
    </section>
    <section class="card">
      <table>
        <tr><th>Name</th><th>Company</th><th>Email</th><th>Phone</th><th></th></tr>
        ${clients.map((c) => `
          <tr>
            <td>${esc(c.name)}</td><td>${esc(c.company)}</td><td>${esc(c.email)}</td><td>${esc(c.phone)}</td>
            <td><button class="secondary" data-edit="${c.id}">Edit</button>
                <button class="danger" data-del="${c.id}">Delete</button></td>
          </tr>`).join("")}
      </table>
    </section>`;

  const form = $("#client-form");
  const reset = () => {
    form.reset();
    form.elements.cid.value = "";
    $("#client-title").textContent = "Add a client";
  };
  $("#client-clear").onclick = reset;

  form.onsubmit = run(async (e) => {
    e.preventDefault();
    const { cid, ...body } = formData(form);
    await api(cid ? `/clients/${cid}` : "/clients", { method: cid ? "PUT" : "POST", body });
    toast("Client saved");
    showClients();
  });

  document.querySelectorAll("[data-edit]").forEach((btn) => btn.onclick = () => {
    const c = clients.find((x) => x.id == btn.dataset.edit);
    form.elements.cid.value = c.id;
    for (const key of ["name", "company", "email", "phone"]) form.elements[key].value = c[key] ?? "";
    $("#client-title").textContent = "Edit client";
  });

  document.querySelectorAll("[data-del]").forEach((btn) => btn.onclick = run(async () => {
    if (!confirm("Delete this client? Their projects stay, unlinked.")) return;
    await api(`/clients/${btn.dataset.del}`, { method: "DELETE" });
    showClients();
  }));
}

// ---------- Projects list ----------

async function showProjects() {
  const [projects, clients] = await Promise.all([api("/projects"), api("/clients")]);
  $("#app").innerHTML = `
    <h2>Projects</h2>
    <section class="card">
      <h3>New project</h3>
      <form id="project-form" class="grid-form">
        <select name="client_id" data-int>
          <option value="">No client</option>
          ${clients.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join("")}
        </select>
        <input name="title" placeholder="Project title" required>
        <input name="deadline" type="date">
        <input name="budget" type="number" step="0.01" placeholder="Fee">
        <textarea name="original_request" placeholder="Paste the client's message here"></textarea>
        <button>Create project</button>
      </form>
    </section>
    <section class="card">
      <table>
        <tr><th>Project</th><th>Client</th><th>Deadline</th><th>Status</th></tr>
        ${projects.map((p) => `
          <tr>
            <td><a href="#/projects/${p.id}">${esc(p.title)}</a></td>
            <td>${esc(p.client_name)}</td><td>${esc(p.deadline)}</td><td>${esc(p.status)}</td>
          </tr>`).join("")}
      </table>
    </section>`;

  $("#project-form").onsubmit = run(async (e) => {
    e.preventDefault();
    const { id } = await api("/projects", { method: "POST", body: formData(e.target) });
    location.hash = `#/projects/${id}`;
  });
}

// ---------- Project detail ----------

async function showProject(id) {
  const [p, feas, check] = await Promise.all([
    api(`/projects/${id}`),
    api(`/projects/${id}/feasibility`),
    api(`/projects/${id}/payment-check`),
  ]);
  const brief = p.brief || { confirmed: [], unclear: [], questions: [] };
  const lines = (arr) => esc((arr || []).join("\n"));

  
const taskItems = p.tasks.map((t) => `
  <li class="${t.parent_id ? "sub" : ""}">
    <span class="badge ${t.priority}">${esc(t.priority)}</span>
    <strong>${esc(t.title)}</strong>
    ${t.est_hours ? `<small>${t.est_hours} h</small>` : ""}
    ${t.due_date ? `<small>due ${esc(t.due_date)}</small>` : ""}

    <button type="button" class="secondary" data-edit-task="${t.id}">Edit</button>

    <select data-status="${t.id}">
      ${["todo", "doing", "done"].map((s) =>
        `<option ${s === t.status ? "selected" : ""}>${s}</option>`
      ).join("")}
    </select>

    <button class="danger" data-del-task="${t.id}">x</button>
  </li>`).join("");


  const paymentRows = p.payments.map((pay) => `
    <tr class="${pay.overdue ? "overdue" : ""}">
      <td>${esc(pay.label)}</td>
      <td>${money(pay.amount)}</td>
      <td><input type="number" step="0.01" value="${pay.amount_paid}" data-paid="${pay.id}"></td>
      <td>${esc(pay.due_date)}</td>
      <td>${pay.overdue ? "OVERDUE" : esc(pay.status)}</td>
    </tr>`).join("");

  const feasHtml = feas.available_hours === undefined
    ? `<p>${esc(feas.message)}</p>`
    : `<p>Estimated work: <strong>${feas.total_hours} h</strong></p>
       <p>Available before the deadline: <strong>${feas.available_hours} h</strong> over ${feas.working_days} working days.</p>
       <p class="${feas.status}">${esc(feas.message)}</p>`;

  $("#app").innerHTML = `
    <p><a href="#/projects">&larr; All projects</a></p>
    <h2>${esc(p.title)}</h2>

    <div class="grid">
      <section class="card">
        <h3>Project details</h3>
        <form id="details" class="grid-form">
          <input type="hidden" name="client_id" data-int value="${p.client_id ?? ""}">
          <input name="title" value="${esc(p.title)}" required>
          <input name="deadline" type="date" value="${esc(p.deadline)}">
          <input name="budget" type="number" step="0.01" value="${p.budget ?? ""}" placeholder="Fee">
          <select name="status">
            ${["active", "completed"].map((s) => `<option ${s === p.status ? "selected" : ""}>${s}</option>`).join("")}
          </select>
          <textarea name="description" placeholder="Description">${esc(p.description)}</textarea>
          <textarea name="original_request" rows="4" placeholder="Client message">${esc(p.original_request)}</textarea>
          <button>Save details</button>
        </form>
      </section>

      <section class="card">
        <h3>Requirements brief</h3>
        <p class="hint">Save the client message in the details first. AI suggestions are not final until you save the brief.</p>
        <form id="brief">
          <label>Confirmed requirements (one per line)
            <textarea name="confirmed" rows="4">${lines(brief.confirmed)}</textarea></label>
          <label>Unclear points
            <textarea name="unclear" rows="3">${lines(brief.unclear)}</textarea></label>
          <label>Questions for the client
            <textarea name="questions" rows="3">${lines(brief.questions)}</textarea></label>
          <button>Save brief</button>
          <button type="button" id="analyse" class="secondary">Analyse request with AI</button>
        </form>
      </section>
    </div>

    <div class="grid">
      <section class="card">
        <h3>Tasks</h3>
        <ul class="tasks">${taskItems || "<li>No tasks yet.</li>"}</ul>
        <form id="task-form" class="grid-form">
          <input name="title" placeholder="Task title" required>
          <input name="description" placeholder="Description">
          <select name="priority"><option>low</option><option selected>medium</option><option>high</option></select>
          <input name="est_hours" type="number" step="0.5" min="0" value="1" placeholder="Hours">
          <input name="start_date" type="date">
          <input name="due_date" type="date">
          <select name="parent_id" data-int>
            <option value="">Main task</option>
            ${p.tasks.filter((t) => !t.parent_id).map((t) => `<option value="${t.id}">${esc(t.title)}</option>`).join("")}
          </select>
          <button>Add task</button>
        </form>
        <h4>AI task suggestions</h4>
        <button id="suggest" class="secondary">Suggest tasks from brief</button>
        <div id="suggestions"></div>
      </section>

      <section class="card">
        <h3>Deadline check</h3>
        ${feasHtml}
        <h3>Payments</h3>
        ${check.issues.length
          ? `<ul class="warn">${check.issues.map((i) => `<li>${esc(i)}</li>`).join("")}</ul>`
          : `<p class="ok">Payment terms look complete.</p>`}
        <table>
          <tr><th>Milestone</th><th>Amount</th><th>Paid</th><th>Due</th><th>Status</th></tr>
          ${paymentRows}
        </table>
        <form id="pay-form" class="grid-form">
          <input name="label" placeholder="Milestone (e.g. Advance)" required>
          <input name="amount" type="number" step="0.01" placeholder="Amount" required>
          <input name="amount_paid" type="number" step="0.01" value="0" placeholder="Paid so far">
          <input name="due_date" type="date">
          <button>Add payment</button>
        </form>
      </section>
    </div>`;

  // Details and brief
  $("#details").onsubmit = run(async (e) => {
    e.preventDefault();

    const result = await api(`/projects/${id}`, {
        method: "PUT",
        body: formData(e.target)
    });

    if (result.brief) {
        $("#brief").elements.confirmed.value =
            result.brief.confirmed.join("\n");

        $("#brief").elements.unclear.value =
            result.brief.unclear.join("\n");

        $("#brief").elements.questions.value =
            result.brief.questions.join("\n");
    }

    toast("Details saved and requirements updated!");
  });

  $("#brief").onsubmit = run(async (e) => {
    e.preventDefault();
    const f = formData(e.target);
    await api(`/projects/${id}/brief`, {
      method: "PUT",
      body: { confirmed: split(f.confirmed), unclear: split(f.unclear), questions: split(f.questions) },
    });
    toast("Brief saved");
  });

  
  $("#analyse").onclick = run(async () => {
    const button = $("#analyse");

    button.disabled = true;
    button.textContent = "Analysing...";

    try {
        const r = await api(`/projects/${id}/analyse`, {
            method: "POST"
        });

        if (!r.ai) {
          toast("AI is taking too long or is temporarily unavailable. Please try again.");
          return;
        }

        const f = $("#brief").elements;

        f.confirmed.value = r.confirmed.join("\n");
        f.unclear.value = r.unclear.join("\n");
        f.questions.value = r.questions.join("\n");

        toast("AI analysis completed successfully!");
        
    } finally {
        button.disabled = false;
        button.textContent = "Analyse request with AI";
    }
  });


  
  // Edit main tasks and subtasks
  document.querySelectorAll("[data-edit-task]").forEach((btn) => {
    btn.onclick = run(async () => {
      const t = p.tasks.find((x) => x.id == btn.dataset.editTask);
      if (!t) return;

      const title = prompt("Task title:", t.title);
      if (title === null) return;
      if (!title.trim()) {
        toast("Task title cannot be empty");
        return;
      }

      const description = prompt("Description:", t.description || "");
      if (description === null) return;

      const priority = prompt("Priority (low, medium, high):", t.priority);
      if (priority === null) return;
      if (!["low", "medium", "high"].includes(priority.toLowerCase())) {
        toast("Enter low, medium, or high");
        return;
      }

      const hours = prompt("Estimated hours:", t.est_hours ?? 1);
      if (hours === null) return;

      const startDate = prompt("Start date (YYYY-MM-DD):", t.start_date || "");
      if (startDate === null) return;

      const dueDate = prompt("Due date (YYYY-MM-DD):", t.due_date || "");
      if (dueDate === null) return;

      await api(`/tasks/${t.id}`, {
        method: "PUT",
        body: {
          ...taskBody(t),
          title: title.trim(),
          description,
          priority: priority.toLowerCase(),
          est_hours: Number(hours),
          start_date: startDate || null,
          due_date: dueDate || null
        }
      });

      toast("Task updated successfully");
      showProject(id);
    });
  });

  // Tasks
  $("#task-form").onsubmit = run(async (e) => {
    e.preventDefault();
    await api(`/projects/${id}/tasks`, { method: "POST", body: formData(e.target) });
    showProject(id);
  });

  document.querySelectorAll("[data-status]").forEach((sel) => sel.onchange = run(async () => {
    const t = p.tasks.find((x) => x.id == sel.dataset.status);
    await api(`/tasks/${t.id}`, { method: "PUT", body: { ...taskBody(t), status: sel.value } });
    showProject(id);
  }));

  document.querySelectorAll("[data-del-task]").forEach((btn) => btn.onclick = run(async () => {
    await api(`/tasks/${btn.dataset.delTask}`, { method: "DELETE" });
    showProject(id);
  }));

  $("#suggest").onclick = run(async () => {
    const r = await api(`/projects/${id}/suggest-tasks`, { method: "POST" });
    $("#suggestions").innerHTML = `
      <p class="hint">${r.ai ? "Suggested by AI" : "AI unavailable, so a standard template is shown"}. Tick the tasks to add.</p>
      ${r.tasks.map((t, i) => `
        <label class="check"><input type="checkbox" value="${i}" checked>
          ${esc(t.title)} (${t.est_hours} h, ${esc(t.priority)})</label>`).join("")}
      <button id="add-suggested">Add selected tasks</button>`;
    $("#add-suggested").onclick = run(async () => {
      const boxes = [...document.querySelectorAll("#suggestions input:checked")];
      for (const box of boxes) {
        const t = r.tasks[box.value];
        await api(`/projects/${id}/tasks`, {
          method: "POST",
          body: { title: t.title, description: t.description, priority: t.priority, est_hours: t.est_hours },
        });
      }
      toast(`${boxes.length} task(s) added`);
      showProject(id);
    });
  });

  // Payments
  $("#pay-form").onsubmit = run(async (e) => {
    e.preventDefault();
    await api(`/projects/${id}/payments`, { method: "POST", body: formData(e.target) });
    showProject(id);
  });

  document.querySelectorAll("[data-paid]").forEach((input) => input.onchange = run(async () => {
    const pay = p.payments.find((x) => x.id == input.dataset.paid);
    await api(`/payments/${pay.id}`, {
      method: "PUT",
      body: { label: pay.label, amount: pay.amount, amount_paid: Number(input.value) || 0, due_date: pay.due_date },
    });
    showProject(id);
  }));
}

// ---------- Profile ----------

async function showProfile() {
  const p = await api("/profile");
  $("#app").innerHTML = `
    <h2>Profile and working hours</h2>
    <section class="card narrow">
      <form id="profile" class="grid-form">
        <label>Name <input name="name" value="${esc(p.name)}" required></label>
        <label>Working days per week (5 = Mon to Fri)
          <input name="work_days" type="number" min="1" max="7" value="${p.work_days}"></label>
        <label>Hours per working day
          <input name="hours_per_day" type="number" step="0.5" min="0.5" max="24" value="${p.hours_per_day}"></label>
        <button>Save</button>
      </form>
    </section>`;
  $("#profile").onsubmit = run(async (e) => {
    e.preventDefault();
    await api("/profile", { method: "PUT", body: formData(e.target) });
    toast("Profile saved");
  });
}


window.addEventListener("hashchange", route);
route();

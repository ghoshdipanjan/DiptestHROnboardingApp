const form = document.querySelector("#person-form");
const peopleContainer = document.querySelector("#people");
const message = document.querySelector("#directory-message");
const formMessage = document.querySelector("#form-message");
let people = [];
let editingId = null;

async function api(url, options = {}) {
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Something went wrong.");
  return data;
}

function element(tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

function resetForm() {
  editingId = null;
  form.reset();
  document.querySelector("#form-title").textContent = "Add a person";
  document.querySelector("#save").textContent = "Add person";
  document.querySelector("#cancel").hidden = true;
  formMessage.textContent = "";
}

function renderPeople() {
  peopleContainer.replaceChildren();
  document.querySelector("#count").textContent = people.length;
  const query = document.querySelector("#search").value.trim().toLowerCase();
  const filtered = people.filter(person =>
    [person.name, person.email, person.department, person.manager].some(value => value.toLowerCase().includes(query))
  );
  message.textContent = filtered.length ? "" : (people.length ? "No people match your search." : "No people yet. Add your first person to get started.");
  filtered.forEach(person => {
    const card = element("article", "", "person-card");
    const top = element("div", "", "card-top");
    const details = element("div", "");
    details.append(element("h3", person.name), element("p", `${person.job_title} · ${person.worker_type}`, "muted"));
    top.append(details, element("span", person.department, "badge"));
    card.append(top, element("p", `${person.email} · Manager: ${person.manager}`), element("p", `Starts ${person.start_date}`));
    card.append(element("p", `Payroll: ${person.payroll_status} · Identity: ${person.identity_status}`, "status"));
    const actions = element("div", "", "actions");
    const edit = element("button", "Edit", "secondary");
    edit.type = "button";
    edit.addEventListener("click", () => {
      editingId = person.id;
      for (const [key, value] of Object.entries(person)) {
        if (form.elements.namedItem(key)) form.elements.namedItem(key).value = value;
      }
      document.querySelector("#form-title").textContent = "Edit person";
      document.querySelector("#save").textContent = "Save changes";
      document.querySelector("#cancel").hidden = false;
      formMessage.textContent = "";
      form.scrollIntoView({ behavior: "smooth", block: "start" });
      form.elements.namedItem("name").focus();
    });
    actions.append(edit);
    for (const system of ["payroll", "identity"]) {
      const button = element("button", `Send to ${system}`, "secondary");
      button.type = "button";
      button.addEventListener("click", async () => {
        button.disabled = true;
        message.textContent = `Sending to ${system}…`;
        try {
          const updated = await api(`/api/people/${person.id}/sync/${system}`, {
            method: "POST", headers: { "Content-Type": "application/json" }, body: "{}"
          });
          await loadPeople();
          message.textContent = updated[`${system}_status`] === "sent"
            ? `Request sent to ${system}. Check the downstream system for provisioning status.`
            : `The record changed while sending to ${system}. Send the updated record again.`;
        } catch (error) {
          message.textContent = error.message;
          button.disabled = false;
        }
      });
      actions.append(button);
    }
    card.append(actions);
    peopleContainer.append(card);
  });
}

async function loadPeople() {
  people = await api("/api/people");
  renderPeople();
}

form.addEventListener("submit", async event => {
  event.preventDefault();
  const data = Object.fromEntries(new FormData(form));
  const id = editingId;
  document.querySelector("#save").disabled = true;
  try {
    await api(id ? `/api/people/${id}` : "/api/people", {
      method: id ? "PUT" : "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data)
    });
    resetForm();
    await loadPeople();
    formMessage.textContent = id ? "Changes saved. Send the updated record to connected systems again." : "Person added.";
  } catch (error) {
    formMessage.textContent = error.message;
  } finally {
    document.querySelector("#save").disabled = false;
  }
});

document.querySelector("#cancel").addEventListener("click", resetForm);
document.querySelector("#search").addEventListener("input", renderPeople);
document.querySelector("#chat-form").addEventListener("submit", async event => {
  event.preventDefault();
  const input = document.querySelector("#chat-input");
  const chat = document.querySelector("#chat");
  const text = input.value.trim();
  if (!text) return;
  chat.append(element("p", `You: ${text}`));
  input.value = "";
  try {
    const data = await api("/api/assistant", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ message: text })
    });
    chat.append(element("p", `Assistant: ${data.reply}`));
  } catch (error) {
    chat.append(element("p", `Assistant: ${error.message}`));
  }
  chat.scrollTop = chat.scrollHeight;
});

loadPeople().catch(error => { message.textContent = error.message; });

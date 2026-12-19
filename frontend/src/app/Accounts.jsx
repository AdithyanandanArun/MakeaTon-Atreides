import { useState, useEffect } from "react";
export default function Accounts({ request }) {
  const [rows, show] = useState([]),
    [msg, set] = useState(""),
    [role, choose] = useState("instructor");
  const load = () =>
    request("/accounts")
      .then(show)
      .catch((e) => set(e.message));
  useEffect(() => {
    load();
  }, [request]);
  async function save(path, options) {
    try {
      await request("/accounts" + path, options);
      set("Account updated");
      load();
      return true;
    } catch (e) {
      set(e.message);
    }
  }
  return (
    <>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          const f = e.target;
          if (
            await save("", {
              method: "POST",
              body: Object.fromEntries(new FormData(f)),
            })
          ) {
            f.reset();
            choose("instructor");
          }
        }}
      >
        <label>
          Role
          <select
            name="role"
            value={role}
            onChange={(e) => choose(e.target.value)}
          >
            {["instructor", "staff", "manager", "student"].map((r) => (
              <option key={r}>{r}</option>
            ))}
          </select>
        </label>
        {role === "student" && (
          <label>
            Converted student ID
            <input type="number" name="student_id" required />
          </label>
        )}
        <label>
          Name
          <input name="name" required />
        </label>
        <label>
          Email
          <input name="email" type="email" required />
        </label>
        <label>
          Password
          <input
            name="password"
            type="password"
            autoComplete="new-password"
            minLength="10"
            required
          />
        </label>
        <button>Create login</button>
      </form>
      <p role="status">{msg}</p>
      <table>
        <thead>
          <tr>
            <th>ID</th>
            <th>Name</th>
            <th>Role</th>
            <th>Email</th>
            <th>Access</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((a) => (
            <tr key={a.id}>
              <td>{a.id}</td>
              <td>{a.name}</td>
              <td>{a.role}</td>
              <td>{a.email || "No login"}</td>
              <td>
                <button
                  onClick={() =>
                    save("/" + a.id + "?active=" + !a.active, {
                      method: "PATCH",
                    })
                  }
                >
                  {a.active ? "Disable" : "Enable"}
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}

import { useState } from 'react';

export const employeeRoles = [
  ['manager', 'Manager'],
  ['technical_staff', 'Technical staff'],
  ['instructor', 'Instructor'],
];

export function EmployeeForm({ pending, onCreate, initialRole = 'manager' }) {
  const [role, setRole] = useState(initialRole);

  async function submit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const body = {
      display_name: data.get('display_name'),
      email: data.get('email'),
      phone: data.get('phone')?.trim() || null,
      role,
      hourly_rate: data.get('hourly_rate'),
    };
    if (role === 'instructor') {
      body.instructor = {
        qualifications: data.get('qualifications')?.trim(),
        categories: data.getAll('categories'),
        weekdays: data.getAll('weekdays').map(Number),
        opens: data.get('opens'),
        closes: data.get('closes'),
      };
    }
    if (await onCreate(body)) {
      form.reset();
      setRole(initialRole);
    }
  }

  return <form id="add-employee" className="auth-form form-columns" onSubmit={submit}>
    <h2 className="col-span-full text-xl font-semibold">Add an employee</h2>
    <label>Full name<input name="display_name" required maxLength={120} autoComplete="off" /></label>
    <label>Email<input name="email" type="email" required maxLength={254} autoComplete="off" /></label>
    <label>Phone (optional)<input name="phone" type="tel" maxLength={24} autoComplete="off" /></label>
    <label>Employee role<select name="role" value={role} onChange={event => setRole(event.target.value)}>
      {employeeRoles.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
    </select></label>
    <label>Hourly pay (₹)<input name="hourly_rate" type="number" inputMode="decimal" min="0.01" step="0.01" max="9999999999.99" required /></label>
    {role === 'instructor' && <>
      <label>Qualifications<input name="qualifications" required /></label>
      <fieldset className="col-span-full flex flex-wrap gap-3">
        <legend className="mb-1 font-semibold">Vehicle categories</legend>
        <label className="!flex !flex-row items-center gap-2"><input type="checkbox" name="categories" value="four_wheeler" />Car</label>
        <label className="!flex !flex-row items-center gap-2"><input type="checkbox" name="categories" value="two_wheeler" />Scooter</label>
      </fieldset>
      <fieldset className="col-span-full flex flex-wrap gap-3">
        <legend className="mb-1 font-semibold">Working days</legend>
        {['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map((day, index) =>
          <label key={day} className="!flex !flex-row items-center gap-2">
            <input type="checkbox" name="weekdays" value={index} />{day}
          </label>)}
      </fieldset>
      <label>Start time (IST)<input name="opens" type="time" required /></label>
      <label>End time (IST)<input name="closes" type="time" required /></label>
    </>}
    <p className="col-span-full text-sm text-slate-600">
      Share the generated password with the employee. It expires in 24 hours and must be changed at first sign-in.
    </p>
    <button disabled={pending}>{pending ? 'Saving…' : 'Create employee account'}</button>
  </form>;
}

export function EmployeeCredential({ credential, onDismiss }) {
  const [message, setMessage] = useState('');

  async function copy() {
    try {
      await navigator.clipboard.writeText(credential.password);
      setMessage('Password copied.');
    } catch {
      setMessage('Select the password and copy it manually.');
    }
  }

  return <section className="panel my-5 p-5" aria-labelledby="employee-credential-title">
    <h2 id="employee-credential-title" className="text-lg font-semibold">Temporary sign-in details</h2>
    <p className="mt-2 break-all">{credential.email}</p>
    <p className="mt-2 text-sm text-slate-600">Copy the password before closing. It’s shown only here.</p>
    <code className="mt-2 block select-all break-all rounded bg-slate-100 p-3">{credential.password}</code>
    <p className="mt-2 text-sm">Expires {new Date(credential.expires_at).toLocaleString()}</p>
    <div className="mt-2 flex flex-wrap gap-x-5">
      <button type="button" className="font-semibold text-blue-700 underline" onClick={copy}>Copy password</button>
      <button type="button" className="text-slate-700 underline" onClick={onDismiss}>Hide password</button>
    </div>
    {message && <p role="status" className="text-sm">{message}</p>}
  </section>;
}

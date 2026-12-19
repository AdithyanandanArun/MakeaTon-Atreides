import { baseUrl } from "../api/client";
import { useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import {
  Action,
  Field,
  Heading,
  Panel,
  money,
  title,
  useData,
  when,
} from "./Desk";

export function Activate() {
  const token = location.hash.slice(1);
  const path = "/auth/invitations/" + encodeURIComponent(token);
  const [preview, , status] = useData(token ? path : null);
  const navigate = useNavigate();
  return (
    <section className="max-w-md">
      <h1>Activate account</h1>
      {status}
      {!token && <p>Open the invitation link provided by your school.</p>}
      {preview && (
        <>
          <p className="subtitle">
            {preview.display_name} · {title(preview.purpose)}
          </p>
          <Action
            path={path + "/activate"}
            label="Activate and sign in"
            onDone={() => navigate("/sign-in", { replace: true })}
          >
            <Field name="email" value={preview.email || ""} type="email" />
            <Field
              name="password"
              type="password"
              label="New password (15+ characters)"
              minLength={15}
              maxLength={128}
              autoComplete="new-password"
            />
          </Action>
        </>
      )}
    </section>
  );
}

function Signature({ sid, office }) {
  const pad = useRef(),
    drawn = useRef(false);
  const [form, , status] = useData("/students/enrolment-form");
  const path = "/students/" + sid + "/enrolment-signatures";
  const [signed, refresh, info] = useData(path);
  function clear() {
    pad.current.getContext("2d").clearRect(0, 0, 720, 210);
    drawn.current = false;
  }
  function draw(e) {
    const canvas = pad.current,
      ctx = canvas.getContext("2d"),
      rect = canvas.getBoundingClientRect();
    const x = ((e.clientX - rect.left) * 720) / rect.width,
      y = ((e.clientY - rect.top) * 210) / rect.height;
    if (e.type === "pointerdown") {
      canvas.setPointerCapture(e.pointerId);
      ctx.beginPath();
      ctx.moveTo(x, y);
    } else if (canvas.hasPointerCapture(e.pointerId)) {
      ctx.lineWidth = 3;
      ctx.lineCap = "round";
      ctx.lineTo(x, y);
      ctx.stroke();
      drawn.current = true;
    }
  }
  return (
    <Panel label="Enrolment declaration & signatures">
      {status}
      {info}
      {signed?.map((s) => (
        <p className="desk-item" key={s.id}>
          Signed by {s.signer_name} · {when(s.signed_at)} · v{s.form_version}
        </p>
      ))}
      {form && (
        <>
          <p className="my-3">{form.body}</p>
          <canvas
            ref={pad}
            width="720"
            height="210"
            className="w-full max-w-xl touch-none rounded-xl border border-slate-300 bg-slate-50"
            aria-label="Draw your signature here"
            onPointerDown={draw}
            onPointerMove={draw}
          />
          <button className="desk-link" onClick={clear}>
            Clear signature
          </button>
          <Action
            path={path}
            label="Sign declaration"
            confirmText="Save your signature with this declaration?"
            reset
            onDone={() => {
              clear();
              refresh();
            }}
            prepare={(v) => {
              if (!drawn.current) throw new Error("Sign in the box first.");
              return {
                ...v,
                form_version: form.version,
                signature_data_url: pad.current.toDataURL(),
              };
            }}
          >
            <Field name="signer_name" label="Full name of signer" />
            {office && (
              <Field
                name="signer_relation"
                choices={["self", "parent", "guardian"]}
              />
            )}
          </Action>
        </>
      )}
    </Panel>
  );
}

function TemporaryAccess({ sid }) {
  const [issued, setIssued] = useState(null);
  const { user } = useAuth();
  if (!["admin", "manager"].includes(user.role)) return null;
  return <Panel label="Temporary learner sign-in">
    {issued ? <>
      <p>Give this password privately to {issued.email}. It expires {when(issued.expires_at)} and must be changed on first sign-in.</p>
      <p><code style={{overflowWrap: "anywhere"}}>{issued.password}</code></p>
      <button type="button" onClick={() => setIssued(null)}>Hide permanently</button>
    </> : <Action path={"/auth/students/" + sid + "/temporary-password"} label="Issue temporary password" onDone={setIssued}>
      <p>For a walk-in without a login. This replaces any outstanding activation link.</p>
      <Field name="email" label="Email if missing from profile" type="email" optional />
    </Action>}
  </Panel>;
}

function Access({ sid, office }) {
  const root = "/students/" + sid;
  const path = (office ? root : "/students/me") + "/guardians";
  const [people, load, status] = useData(path);
  const [invite, setInvite] = useState();
  const relation = (
    <Field
      name="relation"
      choices={["guardian", "mother", "father", "other"]}
    />
  );
  const consent = (
    <Field
      name="consent_note"
      label="How did the learner consent?"
      minLength={10}
    />
  );
  return (
    <>
      {office && (
        <Panel label="Create activation link">
          <Action
            path={root + "/activation-invitation"}
            label="Invite learner"
            onDone={setInvite}
          >
            <Field name="email" type="email" optional />
          </Action>
          <Action
            path={root + "/guardian-invitations"}
            label="Invite guardian"
            onDone={(r) => {
              setInvite(r.invitation);
              load();
            }}
          >
            <Field name="display_name" label="Guardian name" />
            <Field name="email" type="email" />
            {relation}
            {consent}
          </Action>
          {invite && (
            <div role="status">
              <p>
                Share this single-use link privately with the {invite.purpose}.
                Expires {when(invite.expires_at)}.
              </p>
              <input
                aria-label="Private activation link"
                className="w-full"
                readOnly
                onFocus={(e) => e.target.select()}
                value={location.origin + "/activate#" + invite.token}
              />
            </div>
          )}
        </Panel>
      )}
      <Panel label="Family access">
        <p>
          Authorized guardians can see lessons, results and invoice summaries.
        </p>
        <Action
          path={path}
          label="Authorize parent"
          onDone={load}
          reset
          confirmText="Share this learner’s progress and invoice summaries with this account?"
        >
          <Field name="parent_email" type="email" />
          {relation}
          {office && consent}
        </Action>
        {status}
        {people?.map((p) => (
          <div key={p.id} className="desk-item">
            {p.parent_name} · {p.relation} · {p.status}
            {p.status === "active" && (
              <Action
                path={path + "/" + p.id}
                method="DELETE"
                label="Revoke access"
                onDone={load}
                confirmText="Revoke this guardian’s access?"
              />
            )}
          </div>
        ))}
      </Panel>
      <Signature sid={sid} office={office} />
    </>
  );
}

function PracticalProgress({ id }) {
  const [category, setCategory] = useState("four_wheeler");
  const [progress, , status] = useData(`/assessments/parent/children/${id}/progress?vehicle_category=${category}`);
  return <article className="desk-card">
    <h2>Practical progress</h2>
    <label>Vehicle category <select value={category} onChange={e => setCategory(e.target.value)}>
      <option value="four_wheeler">Four-wheeler</option><option value="two_wheeler">Two-wheeler</option>
    </select></label>
    {status}
    {progress && <><p>{progress.assessed_lessons_count} assessed lessons · {progress.overall_mastery_pct}% mastery</p>
      <p>Test readiness: {title(progress.readiness_status)}</p>
      {progress.timeline?.length > 0 && <div><h3>Progress by lesson</h3>
        <p>Average of skills rated in each lesson (out of 5).</p>
        {progress.timeline.map(point => <div key={point.lesson_id} className="desk-item">
          {new Date(point.lesson_date).toLocaleDateString()} · lesson {point.lesson_id} · {point.average_score}/5
          <progress value={point.average_score} max="5" aria-label={`Lesson ${point.lesson_id} average score`} />
        </div>)}
      </div>}
      {progress.skills.map(skill => <p className="desk-item" key={skill.name}>{skill.name} · {skill.latest_score == null ? "Unrated" : `${skill.latest_score}/5 · ${skill.trend}`}</p>)}
    </>}
  </article>;
}

function Children() {
  const [children, , status] = useData("/students/parent/children");
  const [choice, select] = useState();
  const id = choice || children?.[0]?.student_id;
  const [data, , info] = useData(id && "/students/parent/children/" + id);
  return (
    <section>
      <Heading label="My family">
        {id && (
          <Field
            name="child"
            label="Learner"
            choices={children.map((c) => [c.student_id, c.display_name])}
            onChange={(e) => select(e.target.value)}
          />
        )}
      </Heading>
      {status}
      {info}
      {children?.length === 0 && (
        <p>
          No linked learners yet. Ask your learner to authorize your email under
          Family access.
        </p>
      )}
      {data && (
        <div key={id}>
          <div className="desk-grid">
            {Object.entries(data.completed_sessions).map(([k, v]) => (
              <article key={k}>
                <small>{title(k)} completed</small>
                <strong>{v}</strong>
              </article>
            ))}
          </div>
          <PracticalProgress key={id} id={id} />
          <article className="desk-card">
            <h2>Upcoming sessions</h2>
            {!data.upcoming_sessions.length && <p>No upcoming sessions</p>}
            {data.upcoming_sessions.map((b) => (
              <p className="desk-item" key={b.id}>
                {when(b.start_at)} · {title(b.kind)} · {title(b.status)}
              </p>
            ))}
          </article>
          <article className="desk-card">
            <h2>Licence progress</h2>
            <p>Latest test · {data.test_result || "No result"}</p>
            {data.licence_applications.map((a, i) => (
              <p key={i}>
                {title(a.category)} · {a.kind} · {title(a.status)}
              </p>
            ))}
          </article>
          <article className="desk-card">
            <h2>Invoices</h2>
            {!data.invoices.length && <p>No invoices</p>}
            {data.invoices.map((i) => (
              <p className="desk-item" key={i.invoice_number}>
                {i.course_name} · {money(i.total_amount)} · {title(i.status)}
                {i.payer_document_id && <a className="desk-link" href={baseUrl + "/api/v1/students/parent/children/" + id + "/invoices/" + i.payer_document_id + "/document.pdf"}>Invoice PDF</a>}
              </p>
            ))}
          </article>
          <Signature sid={id} />
        </div>
      )}
    </section>
  );
}

function Directory() {
  const { user } = useAuth();
  const [q, search] = useState("");
  const [people, load, status] = useData(
    q.length >= 2 ? "/auth/directory?q=" + encodeURIComponent(q) : null,
  );
  return (
    <Panel label="Find an account">
      <div className="desk-form">
        <label>
          Name or email
          <input
            type="search"
            value={q}
            onChange={(e) => search(e.target.value)}
          />
        </label>
      </div>
      {status}
      {people?.items.map((a) => (
        <div key={a.id} className="desk-item">
          {a.display_name} · {a.email} · {title(a.role)} ·{" "}
          {a.active ? "Active" : "Suspended"}
          {user.role !== "technical_staff" &&
            ["student", "parent"].includes(a.role) && (
              <Action
                path={"/auth/directory/" + a.id}
                method="PATCH"
                label={a.active ? "Suspend" : "Restore"}
                prepare={() => ({ active: !a.active })}
                onDone={load}
                confirmText="Change access for this account?"
              />
            )}
        </div>
      ))}
    </Panel>
  );
}

function Admissions() {
  const [q, search] = useState("");
  const [person, pick] = useState({});
  const [sid, focus] = useState();
  const [matches, , status] = useData(
    q.length >= 2 ? "/students/lookup?q=" + encodeURIComponent(q) : null,
  );
  const [courses] = useData("/courses");
  const [path, setPath] = useState("direct");
  const cats = ["two_wheeler", "four_wheeler"];
  return (
    <section>
      <Heading label="Admissions">
        <Link to="/students" className="desk-link">
          Student records
        </Link>
      </Heading>
      <article className="desk-card">
        <h2>Find a learner or enquiry</h2>
        <div className="desk-form">
          <label>
            Search by name, email or phone
            <input
              type="search"
              value={q}
              onChange={(e) => search(e.target.value)}
            />
          </label>
        </div>
        {status}
        {person.enquiry_id && <p>Enquiry #{person.enquiry_id} selected. Choose a matching learner below to reuse their records.</p>}
        {matches?.learners.map((s) => (
          <button
            className="desk-link"
            key={s.id}
            onClick={() => {
              pick({ ...s, name: s.display_name, student_id: s.id,
                enquiry_id: person.enquiry_id, email: s.email || person.email });
              focus(s.id);
            }}
          >
            {s.display_name} · #{s.id} · {s.phone}
          </button>
        ))}
        {matches?.enquiries.map((e) => (
          <button
            className="desk-link"
            key={e.id}
            onClick={() => {
              pick({ ...e, enquiry_id: e.id });
              focus(null);
            }}
          >
            Enquiry #{e.id} · {e.name}
          </button>
        ))}
        {matches && !matches.learners.length && !matches.enquiries.length && (
          <p className="empty-state">No matches found.</p>
        )}
        <button
          className="desk-link"
          onClick={() => {
            pick({});
            focus(null);
            search("");
          }}
        >
          New walk-in
        </button>
      </article>
      <Panel
        label={
          person.student_id
            ? "Add registration for " + person.name + (person.enquiry_id ? " · enquiry #" + person.enquiry_id : "")
            : person.enquiry_id
              ? "Convert " + person.name
              : "Register a walk-in"
        }
        open={!sid}
      >
        <Action
          key={JSON.stringify(person)}
          path="/students/admissions"
          label="Save admission"
          onDone={(r) => {
            focus(r.student.id);
            pick({ ...person, student_id: r.student.id, enquiry_id: undefined });
          }}
          prepare={(v) => {
            const categories = v.category === "both" ? cats : [v.category];
            return {
              name: v.name,
              phone: v.phone,
              email: v.email,
              path,
              categories,
              student_id: person.student_id,
              enquiry_id: person.enquiry_id,
              allow_duplicate_phone: !!v.separate,
              courses: categories
                .filter((k) => v[k])
                .map((k) => ({ category: k, course_id: Number(v[k]) })),
            };
          }}
        >
          <Field name="name" value={person.name} />
          <Field name="phone" type="tel" value={person.phone} />
          <Field
            name="email"
            type="email"
            value={person.email || ""}
            optional
          />
          <Field
            name="path"
            label="Admission type"
            value={path}
            choices={["direct", "trial"]}
            onChange={(e) => setPath(e.target.value)}
          />
          <Field name="category" choices={[...cats, "both"]} />
          {path === "direct" &&
            cats.map((k) => (
              <Field
                key={k}
                name={k}
                label={title(k) + " course"}
                optional
                choices={[
                  ["", "Assign later"],
                  ...(courses || [])
                    .filter(
                      (c) => c.active && [k, "combined"].includes(c.category),
                    )
                    .map((c) => [c.id, c.name]),
                ]}
              />
            ))}
          {!person.student_id && (
            <label>
              Separate learner sharing this phone
              <input type="checkbox" name="separate" />
            </label>
          )}
        </Action>
      </Panel>
      {sid && (
        <div key={sid}>
          <h2 className="text-xl font-bold">Learner #{sid}</h2>
          <Link className="desk-link" to={"/students/" + sid + "/documents"}>
            Documents
          </Link>
          <Link className="desk-link" to={"/students/" + sid + "/licensing"}>
            Licence
          </Link>
          <Link
            className="desk-link"
            to={"/operations?page=billing&student=" + sid}
          >
            Invoice
          </Link>
          <TemporaryAccess key={sid} sid={sid} />
          <Access key={"access-" + sid} sid={sid} office />
        </div>
      )}
      <Directory />
    </section>
  );
}

export default function Family() {
  const { user } = useAuth();
  if (user.role === "parent") return <Children />;
  if (user.role === "student")
    return (
      <section>
        <Heading label="Family & consent" />
        <Access sid={user.studentId} />
      </section>
    );
  return <Admissions />;
}

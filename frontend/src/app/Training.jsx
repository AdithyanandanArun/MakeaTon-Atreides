import { useState } from "react";
import { Link } from "react-router-dom";
import {
  Action,
  Field,
  Heading,
  Panel,
  title,
  today,
  useData,
  when,
  money,
} from "./Desk";

export function Rto() {
  const [start, from] = useState(today),
    [end, until] = useState(() =>
      new Date(Date.now() + 30 * 86400000).toISOString().slice(0, 10),
    );
  const [data, , status] = useData(
    start && end && "/licensing/calendar?start=" + start + "&end=" + end,
  );
  return (
    <section>
      <Heading label="RTO calendar">
        <Link className="desk-link" to="/students">
          Student records
        </Link>
      </Heading>
      <div className="desk-form">
        <Field
          name="start"
          type="date"
          value={start}
          onChange={(e) => from(e.target.value)}
        />
        <Field
          name="end"
          type="date"
          value={end}
          onChange={(e) => until(e.target.value)}
        />
      </div>
      {status}
      {data?.length === 0 && <p className="empty-state">No appointments for these dates.</p>}
      {data?.map((a) => (
        <article className="desk-card" key={a.application_id + "-" + a.number}>
          <p className="eyebrow">
            {when(a.starts_at)} · {a.location}
          </p>
          <h2>
            {a.student_name} · {title(a.category)}
          </h2>
          <p>
            {title(a.kind)} · Attempt {a.number} · {a.outcome || "Scheduled"}
          </p>
          {a.vehicle_id && (
            <p>
              Vehicle #{a.vehicle_id} · Booking #{a.booking_id}
            </p>
          )}
          <Link
            className="desk-link"
            to={"/students/" + a.student_id + "/licensing"}
          >
            Review application
          </Link>
        </article>
      ))}
    </section>
  );
}

export function Assign({ exam, resource }) {
  const ids = (s) => (s ? s.split(",").map((x) => Number(x.trim())) : []);
  return (
    <Panel label="Assign to learners or sessions">
      <Action
        path={
          exam
            ? "/learning/exams/" + exam + "/assignments"
            : "/learning/assignments/batch"
        }
        prepare={(v) => ({
          ...v,
          resource_id: resource,
          student_ids: ids(v.student_ids),
          booking_ids: ids(v.booking_ids),
        })}
        reset
        label="Assign"
      >
        <Field
          name="student_ids"
          label="Student IDs, separated by commas"
          optional
        />
        <Field
          name="booking_ids"
          label="Booking IDs, separated by commas"
          optional
        />
        <Field name="due_at" type="datetime-local" optional />
        <Field name="notes" optional />
      </Action>
    </Panel>
  );
}

function Windows({ id }) {
  const base = "/instructors/" + id;
  const [shifts, refresh, status] = useData(base + "/shifts");
  const [blocks, load, info] = useData(base + "/blocks");
  const days = [
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
  ];
  return (
    <>
      <h2>Weekly shifts</h2>
      {status}
      <Action path={base + "/shifts"} label="Add shift" onDone={refresh}>
        <Field name="weekday" choices={days.map((d, i) => [i, d])} />
        <Field name="opens" type="time" />
        <Field name="closes" type="time" />
        <Field
          name="category"
          choices={[
            ["", "All qualified categories"],
            "two_wheeler",
            "four_wheeler",
          ]}
          optional
        />
      </Action>
      {shifts?.map((s) => (
        <Action
          key={s.id}
          method="DELETE"
          path={base + "/shifts/" + s.id}
          label="Remove shift"
          onDone={refresh}
        >
          <span>
            {days[s.weekday]} · {s.opens} – {s.closes} · {s.category || "All"}
          </span>
        </Action>
      ))}
      <h2>Time away</h2>
      {info}
      <Action path={base + "/blocks"} label="Block time" onDone={load} reset>
        <Field name="start_at" type="datetime-local" />
        <Field name="end_at" type="datetime-local" />
        <Field name="reason" />
      </Action>
      {blocks?.map((b) => (
        <Action
          key={b.id}
          method="DELETE"
          path={base + "/blocks/" + b.id}
          label="Remove block"
          onDone={load}
        >
          <span>
            {when(b.start_at)} – {when(b.end_at)} · {b.reason}
          </span>
        </Action>
      ))}
    </>
  );
}
export function Capacity({ user, instructors, date, refresh }) {
  const [id, pick] = useState(""),
    [query, run] = useState("");
  const [rows, , status] = useData(query);
  const coach = user.role === "instructor";
  const selected = coach ? user.id : id;
  return (
    <>
      <Panel label="Shifts & absences">
        {!coach && (
          <div className="desk-form">
            <Field
              name="coach"
              label="Instructor"
              choices={[
                ["", "Choose an instructor"],
                ...instructors.map((i) => [i.id, i.name]),
              ]}
              onChange={(e) => pick(e.target.value)}
            />
          </div>
        )}
        {selected && <Windows id={selected} key={selected} />}
      </Panel>
      {!coach && (
        <Panel label="Capacity & reassignment">
          <form
            className="desk-form"
            onSubmit={(e) => {
              e.preventDefault();
              const v = Object.fromEntries(new FormData(e.target));
              const start = new Date(v.date + "T00:00:00+05:30");
              run(
                "/scheduling/capacity?" +
                  new URLSearchParams({
                    category: v.category,
                    kind: v.kind,
                    start_at: start.toISOString(),
                    end_at: new Date(+start + 86400000 - 1).toISOString(),
                  }),
              );
            }}
          >
            <Field name="date" type="date" value={date} />
            <Field name="category" choices={["four_wheeler", "two_wheeler"]} />
            <Field name="kind" choices={["practical", "trial", "test"]} />
            <button className="primary">Check capacity</button>
          </form>
          {status}
          {rows?.length === 0 && (
            <p>No available periods in the booking window.</p>
          )}
          <div className="desk-grid">
            {rows?.map((r) => (
              <article key={r.start_at}>
                <small>{when(r.start_at)}</small>
                <strong>
                  {r.available_capacity} of {r.compatible_capacity} free
                </strong>
                <progress
                  aria-label="Capacity used"
                  max="1"
                  value={r.utilization}
                />
                <p>
                  {r.waiting_requests} waiting · {r.offered_requests} offered
                </p>
              </article>
            ))}
          </div>
          <h2>Reassign lessons together</h2>
          <Action
            path="/scheduling/reallocation"
            label="Reassign"
            reset
            onDone={refresh}
            prepare={({ ids, ...v }) => ({
              bookings: ids
                .split(",")
                .map((id) => ({ ...v, booking_id: Number(id.trim()) })),
            })}
          >
            <Field name="ids" label="Booking IDs, separated by commas" />
            <Field
              name="instructor_id"
              label="Replacement instructor"
              choices={[
                ["", "Keep instructor"],
                ...instructors.map((i) => [i.id, i.name]),
              ]}
              optional
            />
            <Field
              name="vehicle_id"
              label="Replacement vehicle ID"
              type="number"
              optional
            />
          </Action>
        </Panel>
      )}
    </>
  );
}

export function Packages({ user, rows }) {
  const student = user.role === "student";
  const [list, load, status] = useData("/courses/enrolments");
  return (
    <Panel label="Purchased packages">
      <p className="desk-note">
        An enrolment locks the selected course terms. Paid booking credits are
        shown under Billing.
      </p>
      <Action
        path="/courses/enrolments"
        label="Enrol"
        onDone={load}
        confirmText="Confirm enrolment at the published price?"
        prepare={(v) => ({
          ...v,
          student_id: student ? user.id : v.student_id,
        })}
      >
        {!student && <Field name="student_id" type="number" />}
        <Field
          name="course_id"
          label="Course"
          choices={rows
            .filter((c) => c.active)
            .map((c) => [c.id, c.name + " · " + money(c.price)])}
        />
      </Action>
      {status}
      {list?.map((e) => (
        <div className="desk-item" key={e.id}>
          <b>
            #{e.id} · {e.purchased_terms.course_name}
          </b>{" "}
          · v{e.purchased_terms.course_version} · {money(e.purchased_price)}
          <p>
            Student #{e.student_id} · {e.purchased_terms.lesson_count} lessons ·{" "}
            {e.purchased_terms.duration_days} days
          </p>
          {!student && (
            <Link
              className="desk-link"
              to={
                "/operations?page=billing&student=" +
                e.student_id +
                "&course=" +
                e.course_id +
                "&enrolment=" +
                e.id
              }
            >
              Prepare invoice
            </Link>
          )}
        </div>
      ))}
    </Panel>
  );
}

export function Special({ user }) {
  const student = user.role === "student";
  const base = "/scheduling/special";
  const [items, load, state] = useData(base + "/sessions");
  const [packages, , status] = useData("/courses/enrolments?limit=100");
  const [windowQuery, check] = useState("");
  const [capacity, , progress] = useData(windowQuery);
  return (
    <Panel label="Simulator & theory">
      {status}
      {state}
      <Action
        path={base + "/sessions"}
        label="Reserve session"
        onDone={load}
        prepare={(v) => ({
          ...v,
          student_id: packages.find(
            (p) => p.id === Number(v.course_enrolment_id),
          )?.student_id,
        })}
      >
        <Field
          name="course_enrolment_id"
          label="Enrolment"
          choices={(packages || []).map((p) => [
            p.id,
            "#" +
              p.id +
              " · " +
              p.purchased_terms.course_name +
              (student ? "" : " · Student " + p.student_id),
          ])}
        />
        <Field name="session_type" choices={["simulator", "theory"]} />
        <Field name="start_at" type="datetime-local" />
        <Field name="end_at" type="datetime-local" />
        <button
          type="button"
          className="desk-link"
          onClick={(e) => {
            const f = e.target.form;
            if (!f.reportValidity()) return;
            check(
              base +
                "/capacity?" +
                new URLSearchParams({
                  session_type: f.session_type.value,
                  start_at: new Date(f.start_at.value).toISOString(),
                  end_at: new Date(f.end_at.value).toISOString(),
                }),
            );
          }}
        >
          Check seats
        </button>
      </Action>
      {progress}
      {capacity && (
        <p>
          {capacity.available_capacity} of {capacity.resource_limit} seats
          available at {when(capacity.start_at)}
        </p>
      )}
      {user.role === "manager" && (
        <Action path={base + "/capacity"} method="PUT" label="Set capacity">
          <Field name="simulator_limit" type="number" min="1" />
          <Field name="theory_limit" type="number" min="1" />
        </Action>
      )}
      {items?.map((r) => (
        <div key={r.id} className="desk-item">
          {title(r.session_type)} · {when(r.start_at)} · {title(r.status)} · #
          {r.student_id}
          {r.status === "reserved" && (
            <>
              <Action
                path={base + "/sessions/" + r.id + "/cancel"}
                label="Cancel"
                confirmText="Cancel this reservation?"
                onDone={load}
              />
              {!student && (
                <Action
                  path={base + "/sessions/" + r.id + "/complete"}
                  label="Mark complete"
                  onDone={load}
                />
              )}
            </>
          )}
        </div>
      ))}
    </Panel>
  );
}

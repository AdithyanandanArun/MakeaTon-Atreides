import { useState } from "react";
import { Link } from "react-router-dom";
export default function LessonRecord({ id, request }) {
  const [record, set] = useState(),
    [error, fail] = useState("");
  return (
    <details
      onToggle={(e) => {
        if (e.currentTarget.open)
          request("/lessons/" + id + "/record")
            .then(set)
            .catch((e) => fail(e.message));
      }}
    >
      <summary style={{ cursor: "pointer", color: "#11695d" }}>
        Lesson record and history
      </summary>
      {error || !record ? (
        error || "Loading…"
      ) : (
        <>
          <h3>
            {record.student} · {record.vehicle}
          </h3>
          <p>
            {record.route?.name} ·{" "}
            {[
              record.booking.pickup,
              ...(record.route?.checkpoints || []),
              record.booking.dropoff,
            ]
              .filter(Boolean)
              .join(" → ")}
          </p>
          <dl>
            <div><dt>Pickup</dt><dd>{record.booking.pickup || "Not set"}</dd></div>
            <div><dt>Drop-off</dt><dd>{record.booking.dropoff || "Not set"}</dd></div>
          </dl>
          <p>{record.booking.note}</p>
          {record.booking.student_id && record.booking.kind === "practical" && (
            <Link className="desk-link" to={"/assessments?" + new URLSearchParams({
              student_id: record.booking.student_id, lesson_id: record.booking.id,
              vehicle_category: record.booking.category,
            })}>Skills, focus and readiness</Link>
          )}
          {record.history.map((event) => (
            <p key={event.id}>
              {new Date(event.created_at).toLocaleString()} ·{" "}
              {event.event_type.replaceAll(".", " ")}
            </p>
          ))}
        </>
      )}
    </details>
  );
}

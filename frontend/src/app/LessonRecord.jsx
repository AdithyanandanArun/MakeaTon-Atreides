import { useState } from "react";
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
          <p>{record.booking.note}</p>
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

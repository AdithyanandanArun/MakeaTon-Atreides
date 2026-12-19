import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { Action, Field, Heading, Panel, title, useData, when } from "./Desk";
import WhatsAppSend from "./WhatsAppSend";

function VoiceHelp({ student }) {
  const [message, set] = useState("");
  const [busy, setBusy] = useState(false);
  const active = useRef(null);
  const [error, setError] = useState("");
  useEffect(
    () => () => {
      const speech = active.current;
      if (speech) {
        speech.onend = speech.onerror = speech.onresult = null;
        speech.abort();
      }
    },
    [],
  );
  const Voice = window.SpeechRecognition || window.webkitSpeechRecognition;
  const choices = [
    [
      /price|fee|course|package/,
      "/operations?page=courses",
      "Browse courses and prices",
    ],
    [
      /lesson|book|slot|reschedule|cancel|schedule|availability/,
      "/operations?page=scheduling",
      "Check schedule and bookings",
    ],
    [
      /licen[sc]e|test|rto/,
      student ? "/licensing" : "/rto",
      "Review licence appointments",
    ],
    [/pay|bill|invoice/, "/operations?page=billing", "Review billing"],
    [/call|contact|talk/, "#callback", "Arrange a callback"],
  ];
  const result = choices.find(([pattern]) =>
    pattern.test(message.toLowerCase()),
  );
  function listen() {
    if (active.current) {
      active.current.abort();
      return;
    }
    setError("");
    const speech = new Voice();
    active.current = speech;
    speech.lang = "en-IN";
    speech.onresult = (e) => set(e.results[0][0].transcript);
    speech.onend = () => {
      active.current = null;
      setBusy(false);
    };
    speech.onerror = (event) => {
      active.current = null;
      setBusy(false);
      if (event.error !== "aborted")
        setError(
          "Voice unavailable. Type your question or request a callback.",
        );
    };
    try {
      speech.start();
      setBusy(true);
    } catch {
      speech.onerror({});
    }
  }
  return (
    <Panel label="Find help by voice or text">
      <p className="desk-note">
        Try “book a lesson” or “course fees”. Voice uses your browser’s speech
        service and may send audio to its provider. It only suggests a
        destination.
      </p>
      <div className="desk-form">
        <label>
          What do you need?
          <input value={message} onChange={(e) => set(e.target.value)} />
        </label>
        {Voice && (
          <button className="desk-link" onClick={listen}>
            {busy ? "Stop listening" : "Use microphone"}
          </button>
        )}
      </div>
      {error && <p role="alert">{error}</p>}
      {message &&
        (result ? (
          <Link className="desk-link" to={result[1]}>
            {result[2]}
          </Link>
        ) : (
          <p>Try different words or request a callback below.</p>
        ))}
    </Panel>
  );
}

export default function Calls() {
  const { user } = useAuth(),
    student = user.role === "student";
  const [calls, load, status] = useData("/notifications/calls");
  const [prefs, refresh, info] = useData("/notifications/preferences");
  return (
    <section>
      <Heading label="Callbacks">
        <Link className="desk-link" to="/notifications">
          Inbox
        </Link>
      </Heading>
      <VoiceHelp student={student} />
      <div className="desk-card" id="callback">
        <h2>{student ? "Request a call" : "Plan a call"}</h2>
        <p className="desk-note">
          A team member places the call manually. No automated dialling.
        </p>
        <Action
          path="/notifications/calls" unique
          label={student ? "Request callback" : "Schedule call"}
          reset
          onDone={load}
          prepare={(v) => (student ? { ...v, purpose: "callback" } : v)}
        >
          {!student && (
            <>
              <Field
                name="student_id"
                type="number"
                min="1"
                label="Student ID"
                optional
              />
              {user.role !== "instructor" && (
                <Field
                  name="enquiry_id"
                  type="number"
                  min="1"
                  label="Enquiry ID instead"
                  optional
                />
              )}
              <Field
                name="purpose"
                choices={[
                  "callback",
                  "confirmation",
                  "availability",
                  "reschedule",
                  "reminder",
                  "enquiry",
                ]}
              />
            </>
          )}
          <Field name="booking_id" type="number" min="1" optional />
          <Field
            name="scheduled_at"
            label="Preferred time"
            type="datetime-local"
            optional
          />
        </Action>
      </div>
      <Panel label="Contact preferences">
        {info}
        {prefs && (
          <Action
            path="/notifications/preferences"
            method="PUT"
            label="Save preferences"
            onDone={refresh}
            prepare={(v) => ({
              lesson_reminders: !!v.lesson_reminders,
              whatsapp: !!v.whatsapp,
            })}
          >
            <label>
              Lesson reminders
              <input
                name="lesson_reminders"
                type="checkbox"
                defaultChecked={prefs.lesson_reminders}
              />
            </label>
            <label>
              Allow WhatsApp contact
              <input
                name="whatsapp"
                type="checkbox"
                defaultChecked={prefs.whatsapp}
              />
            </label>
          </Action>
        )}
      </Panel>
      {status}
      {calls?.length === 0 && <p>No calls scheduled.</p>}
      {calls?.map((c) => (
        <article className="desk-card" key={c.id}>
          <h2>
            {c.student_name} · {title(c.purpose)}
          </h2>
          <p>
            {when(c.scheduled_at)} · {title(c.status)} {c.outcome}
          </p>
          {c.phone && (
            <a className="desk-link" href={"tel:" + c.phone}>
              Call {c.phone}
            </a>
          )}
          {c.whatsapp_url && (
            <a
              className="desk-link"
              href={c.whatsapp_url}
              target="_blank"
              rel="noreferrer"
            >
              Open WhatsApp
            </a>
          )}
          {!student && user.role !== "instructor" && (c.whatsapp_url || c.enquiry_id) && (
            <WhatsAppSend
              studentId={c.enquiry_id ? undefined : c.student_id}
              enquiryId={c.enquiry_id || undefined}
              name={c.student_name}
            />
          )}
          {!student && c.status === "scheduled" && (
            <Action
              path={"/notifications/calls/" + c.id}
              method="PATCH"
              label="Log outcome"
              onDone={load}
            >
              <Field
                name="status"
                choices={["completed", "failed", "cancelled"]}
              />
              <Field name="outcome" minLength={2} />
            </Action>
          )}
        </article>
      ))}
    </section>
  );
}

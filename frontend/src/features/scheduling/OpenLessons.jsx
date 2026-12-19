import { useCallback, useEffect, useState } from 'react';

const when = (value, timeZone) => new Intl.DateTimeFormat('en-IN', {
  timeZone, weekday: 'short', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit',
}).format(new Date(value));

// Shared car lessons that still have a free seat. Other learners are never named.
export default function OpenLessons({ request, routes, timeZone, isStaff, onJoined }) {
  const [lessons, setLessons] = useState([]);
  const [choice, setChoice] = useState({});
  const [student, setStudent] = useState('');
  const [problem, setProblem] = useState('');
  const [message, setMessage] = useState('');

  const load = useCallback(async () => {
    const start = new Date();
    const end = new Date(start.getTime() + 30 * 86400000);
    try {
      const rows = await request(`/scheduling/sessions?${new URLSearchParams({
        start_at: start.toISOString(), end_at: end.toISOString(), category: 'four_wheeler',
      })}`);
      setLessons(Array.isArray(rows) ? rows : []);
    } catch (error) {
      setProblem(error?.message || 'Open lessons could not be loaded.');
    }
  }, [request]);

  useEffect(() => { load(); }, [load]);

  async function join(lesson) {
    const pick = choice[lesson.session_id] || {};
    setProblem('');
    setMessage('');
    try {
      await request(`/scheduling/sessions/${lesson.session_id}/join`, {
        method: 'POST',
        body: { pickup: pick.pickup, dropoff: pick.dropoff, ...(isStaff && student ? { student_id: Number(student) } : {}) },
      });
      setMessage('You have a seat in this lesson.');
      onJoined?.();
    } catch (error) {
      setProblem(error?.message || 'That seat could not be reserved.');
    }
    load();
  }

  return <section className="schedule-panel" aria-labelledby="open-lessons-heading">
    <h2 id="open-lessons-heading">Open shared lessons</h2>
    <p>A car lesson holds up to three learners. Pick a stop pair on the lesson's route to take a seat.</p>
    {problem && <p role="alert" className="schedule-alert">{problem}</p>}
    {message && <p role="status" className="schedule-success">{message}</p>}
    {isStaff && <label>Student ID<input type="number" min="1" value={student} onChange={event => setStudent(event.target.value)} /></label>}
    {!lessons.length && <p className="empty-state">No shared lessons have a free seat right now.</p>}
    <ul className="schedule-list">
      {lessons.map(lesson => {
        const route = routes.find(row => row.id === lesson.route_id);
        const pick = choice[lesson.session_id] || {};
        const set = (field, value) => setChoice(current => ({ ...current, [lesson.session_id]: { ...pick, [field]: value } }));
        return <li key={lesson.session_id}>
          <strong>{when(lesson.start_at, timeZone)}</strong> · {lesson.instructor_name || 'Instructor'} · {lesson.vehicle_plate}
          <span> · {lesson.seats_left} of {lesson.seats_total} seats left</span>
          <label>Pickup
            <select value={pick.pickup || ''} onChange={event => set('pickup', event.target.value)}>
              <option value="">Choose a pickup</option>
              {(route?.pickups || []).map(point => <option key={point} value={point}>{point}</option>)}
            </select>
          </label>
          <label>Drop-off
            <select value={pick.dropoff || ''} onChange={event => set('dropoff', event.target.value)}>
              <option value="">Choose a drop-off</option>
              {(route?.dropoffs || []).map(point => <option key={point} value={point}>{point}</option>)}
            </select>
          </label>
          <button type="button" disabled={!pick.pickup || !pick.dropoff || (isStaff && !student)} onClick={() => join(lesson)}>Take a seat</button>
        </li>;
      })}
    </ul>
  </section>;
}

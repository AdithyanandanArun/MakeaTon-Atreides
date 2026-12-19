import { Link } from 'react-router-dom';

const styles = {
  completed: 'border-emerald-600 bg-emerald-600 text-white',
  current: 'border-blue-600 bg-blue-600 text-white',
  blocked: 'border-rose-600 bg-rose-600 text-white',
  upcoming: 'border-slate-400 bg-white text-slate-700',
};

function displayDate(value, timezone) {
  if (!value) return null;
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    const [year, month, day] = value.split('-').map(Number);
    return new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeZone: 'UTC' }).format(new Date(Date.UTC(year, month - 1, day)));
  }
  return new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeStyle: 'short', timeZone: timezone }).format(new Date(value));
}

export function StudentTimeline({ timeline, timezone, isStudent }) {
  if (!timeline) return null;
  const destination = (href) => {
    if (isStudent) return href;
    const student = encodeURIComponent(timeline.student_id);
    if (href === '/documents') return `/students/${student}/documents`;
    if (href === '/licensing') return `/students/${student}/licensing`;
    if (href === '/enrolment') return '/students';
    return href;
  };
  return <section className="rounded-xl border border-slate-200 bg-white p-6" aria-labelledby="timeline-title">
    <h2 id="timeline-title" className="text-xl font-bold">Your driving journey</h2>
    <p className="mt-1 text-sm text-slate-600">Your milestones and recorded dates</p>
    <ol className="mt-6 flex flex-col lg:flex-row">
      {timeline.stages.map((stage, index) => <li key={stage.key} className="relative flex gap-4 pb-6 last:pb-0 lg:min-w-0 lg:flex-1 lg:flex-col lg:gap-3 lg:pb-0 lg:pr-3">
        {index < timeline.stages.length - 1 && <span aria-hidden="true" className="absolute left-4 top-8 h-full w-0.5 bg-slate-300 lg:left-8 lg:top-4 lg:h-0.5 lg:w-[calc(100%-2rem)]" />}
        <span className={`relative z-10 flex h-8 w-8 shrink-0 items-center justify-center rounded-full border-2 text-sm font-bold ${styles[stage.status]}`}>{stage.status === 'completed' ? '✓' : index + 1}</span>
        <div className="min-w-0">
          <h3 className="text-sm font-semibold text-slate-900">{stage.label}</h3>
          <p className="mt-1 text-xs font-semibold capitalize text-slate-700">{stage.status}</p>
          {stage.date && <p className="mt-1 text-xs text-slate-600">{stage.date_label}: {displayDate(stage.date, timezone)}</p>}
          <p className="mt-1 text-xs text-slate-600">{stage.summary}</p>
          <Link className="mt-2 inline-block text-xs font-semibold text-blue-700 underline" to={destination(stage.href)}>View details<span className="sr-only">: {stage.label}</span></Link>
        </div>
      </li>)}
    </ol>
    <div className="mt-6 rounded-lg bg-slate-50 p-4 text-sm">
      <h3 className="font-semibold">Next appointment</h3>
      {timeline.next_appointment ? <p className="mt-1">{timeline.next_appointment.label} · {displayDate(timeline.next_appointment.scheduled_at, timezone)}{timeline.next_appointment.location && ` · ${timeline.next_appointment.location}`} · <Link className="font-semibold text-blue-700 underline" to={destination(timeline.next_appointment.href)}>View details</Link></p> : <p className="mt-1 text-slate-600">No upcoming appointment recorded.</p>}
    </div>
  </section>;
}

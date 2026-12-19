/* Reusable six-stage student lifecycle tracker for dashboards and progress reports. */

const STAGE_STYLES = {
  completed: {
    ring: 'border-emerald-500 bg-emerald-600 text-white',
    card: 'border-emerald-200 bg-emerald-50/40',
    badge: 'bg-emerald-100 text-emerald-800',
    label: 'Completed',
  },
  current: {
    ring: 'border-blue-600 bg-blue-600 text-white',
    card: 'border-blue-300 bg-blue-50/50',
    badge: 'bg-blue-100 text-blue-800',
    label: 'In Progress',
  },
  attention_needed: {
    ring: 'border-rose-600 bg-rose-600 text-white',
    card: 'border-rose-300 bg-rose-50/60',
    badge: 'bg-rose-100 text-rose-800',
    label: 'Action Required',
  },
  upcoming: {
    ring: 'border-slate-300 bg-white text-slate-500',
    card: 'border-slate-200 bg-white',
    badge: 'bg-slate-100 text-slate-600',
    label: 'Upcoming',
  },
};

export function JourneyProgress({ journey, compact = false }) {
  if (!journey) return null;

  return (
    <div className="space-y-5 rounded-xl border border-slate-200 bg-white p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="text-xs font-semibold uppercase tracking-widest text-blue-700">
            Six-Stage Driving Journey
          </p>
          <h2 className="mt-1 text-xl font-bold text-slate-900">
            {journey.student_name || journey.student_id}{' '}
            <span className="text-sm font-normal text-slate-500">
              ({journey.completed_stages_count}/{journey.total_stages} stages completed)
            </span>
          </h2>
        </div>
        <div className="flex items-center gap-2">
          {journey.is_new_enrolment && (
            <span className="rounded-full bg-indigo-100 px-3 py-1 text-xs font-semibold text-indigo-800">
              New Enrolment
            </span>
          )}
          <span className="rounded-full bg-blue-100 px-3 py-1 text-sm font-bold text-blue-800">
            {journey.overall_journey_pct}%
          </span>
        </div>
      </div>

      <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-100">
        <div
          className="h-full rounded-full bg-blue-600 transition-all"
          style={{ width: `${journey.overall_journey_pct}%` }}
        />
      </div>

      <ol className={`grid gap-3 ${compact ? 'sm:grid-cols-3 lg:grid-cols-6' : 'sm:grid-cols-2 lg:grid-cols-3'}`}>
        {journey.stages.map((stage) => {
          const style = STAGE_STYLES[stage.status] || STAGE_STYLES.upcoming;
          return (
            <li key={stage.key} className={`rounded-xl border p-4 ${style.card}`}>
              <div className="flex items-center justify-between gap-2">
                <span
                  className={`flex h-7 w-7 items-center justify-center rounded-full border text-xs font-bold ${style.ring}`}
                >
                  {stage.status === 'completed' ? '✓' : stage.order}
                </span>
                <span className={`rounded px-2 py-0.5 text-xs font-semibold ${style.badge}`}>
                  {style.label}
                </span>
              </div>
              <h3 className="mt-3 text-sm font-semibold text-slate-900">{stage.label}</h3>
              {!compact && <p className="mt-1 text-xs leading-relaxed text-slate-600">{stage.summary}</p>}
              {stage.is_repeat_attempt && (
                <p className="mt-2 inline-block rounded bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-900">
                  Attempt #{stage.attempt_count}
                </p>
              )}
            </li>
          );
        })}
      </ol>

      {!compact && journey.pending_actions && journey.pending_actions.length > 0 && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 p-4">
          <h3 className="text-sm font-semibold text-amber-950">Pending Actions</h3>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-amber-900">
            {journey.pending_actions.map((action, idx) => (
              <li key={idx}>{action}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

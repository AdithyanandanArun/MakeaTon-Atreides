/* Reusable skill mastery and theory progression charts handling empty states gracefully. */

export function SkillMasteryChart({ skills = [] }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-6">
      <h2 className="text-lg font-semibold text-slate-900">Practical Skill Mastery Chart</h2>
      <p className="text-xs text-slate-500">Latest rubric score per skill (0–100%)</p>

      {skills.length === 0 ? (
        <p className="mt-4 text-sm text-slate-500">No practical skill data available yet.</p>
      ) : (
        <div className="mt-4 space-y-3">
          {skills.map((skill) => (
            <div key={skill.rubric_code}>
              <div className="flex items-center justify-between text-xs">
                <span className="font-medium text-slate-800">
                  {skill.label}
                  {skill.is_weak && (
                    <span className="ml-1.5 rounded bg-rose-100 px-1.5 py-0.5 text-[11px] text-rose-800">
                      Weak
                    </span>
                  )}
                </span>
                <span className="text-slate-600">
                  {skill.latest_score !== null ? `${skill.mastery_pct}% (${skill.trend})` : 'Not rated'}
                </span>
              </div>
              <div className="mt-1 h-2.5 w-full overflow-hidden rounded-full bg-slate-100">
                <div
                  className={`h-full rounded-full ${
                    skill.latest_score === null
                      ? 'bg-slate-300'
                      : skill.is_weak
                        ? 'bg-rose-500'
                        : 'bg-blue-600'
                  }`}
                  style={{ width: `${skill.mastery_pct}%` }}
                />
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export function TheoryScoreChart({ attempts = [] }) {
  const width = 460;
  const height = 180;
  const padX = 36;
  const padY = 20;
  const plotW = width - padX * 2;
  const plotH = height - padY * 2;

  const points = attempts.map((a, idx) => {
    const x =
      attempts.length === 1
        ? padX + plotW / 2
        : padX + (idx / (attempts.length - 1)) * plotW;
    const y = padY + plotH - (Math.min(100, Math.max(0, a.score_pct)) / 100) * plotH;
    return { ...a, x, y, idx };
  });

  const polylinePoints = points.map((p) => `${p.x},${p.y}`).join(' ');
  const passY = padY + plotH - 0.6 * plotH;

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-6">
      <h2 className="text-lg font-semibold text-slate-900">Theory &amp; Mock Test Score Trend</h2>
      <p className="text-xs text-slate-500">Chronological attempt percentages (dashed line = 60% pass mark)</p>

      {attempts.length === 0 ? (
        <p className="mt-4 text-sm text-slate-500">
          Complete a road-sign quiz, practice exam or LL mock test to populate this chart.
        </p>
      ) : (
        <div className="mt-4">
          <svg
            viewBox={`0 0 ${width} ${height}`}
            role="img"
            aria-label="Theory score trend chart"
            className="h-44 w-full"
          >
            <line x1={padX} y1={passY} x2={width - padX} y2={passY} stroke="#f59e0b" strokeDasharray="4 4" />
            <text x={4} y={passY + 4} fontSize="10" fill="#b45309">60%</text>
            <line x1={padX} y1={padY + plotH} x2={width - padX} y2={padY + plotH} stroke="#cbd5e1" />
            {points.length > 1 && (
              <polyline
                fill="none"
                stroke="#2563eb"
                strokeWidth="2.5"
                points={polylinePoints}
              />
            )}
            {points.map((p) => (
              <g key={p.attempt_id}>
                <circle cx={p.x} cy={p.y} r="4.5" fill={p.passed ? '#059669' : '#e11d48'} />
                <text x={p.x} y={p.y - 8} textAnchor="middle" fontSize="10" fill="#0f172a">
                  {p.score_pct}%
                </text>
              </g>
            ))}
          </svg>
        </div>
      )}
    </div>
  );
}

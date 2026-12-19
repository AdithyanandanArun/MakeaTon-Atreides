/* Printable Road-Sign Reference grouped by Mandatory, Cautionary and Informatory Indian categories. */
import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';
import { getRoadSignReference } from './learningApi.js';

const SECTIONS = [
  {
    key: 'mandatory',
    title: 'Mandatory (Regulatory) Signs',
    subtitle: 'Legally binding traffic rules and prohibitions under the Motor Vehicles Act.',
    badge: 'bg-rose-100 text-rose-900',
  },
  {
    key: 'cautionary',
    title: 'Cautionary (Warning) Signs',
    subtitle: 'Triangular red-bordered signs alerting drivers to road hazards ahead.',
    badge: 'bg-amber-100 text-amber-900',
  },
  {
    key: 'informatory',
    title: 'Informatory (Guide) Signs',
    subtitle: 'Rectangular blue/green guide signs indicating roadside facilities and directions.',
    badge: 'bg-blue-100 text-blue-900',
  },
];

export function RoadSignReferencePage() {
  const { user } = useAuth();
  const [data, setData] = useState(null);
  const [search, setSearch] = useState('');
  const [categoryFilter, setCategoryFilter] = useState('');
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');

  const loadSigns = useCallback(async () => {
    setLoading(true);
    setErrorMsg('');
    try {
      const result = await getRoadSignReference({ search });
      setData(result);
    } catch (err) {
      setErrorMsg(err.message || 'Could not load road-sign reference.');
    } finally {
      setLoading(false);
    }
  }, [search]);

  useEffect(() => {
    loadSigns();
  }, [loadSigns]);

  const backPath = user?.role === 'student' ? '/learning' : '/learning/manage';
  const visibleSections = SECTIONS.filter((s) => !categoryFilter || categoryFilter === s.key);

  return (
    <section className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1>Road-sign reference</h1>
          <p className="subtitle">
            Verified Mandatory, Cautionary and Informatory Indian road signs with statutory meanings and sources.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 print:hidden">
          <Link
            to={backPath}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            Back to Learning Centre
          </Link>
          <button
            type="button"
            onClick={() => window.print()}
            className="rounded-lg bg-slate-900 px-3 py-2 text-sm font-medium text-white hover:bg-slate-800"
          >
            Print Road-Sign Sheet
          </button>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-3 print:hidden">
        <select
          aria-label="Filter by road-sign category"
          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
          value={categoryFilter}
          onChange={(e) => setCategoryFilter(e.target.value)}
        >
          <option value="">All sign categories</option>
          <option value="mandatory">Mandatory</option>
          <option value="cautionary">Cautionary</option>
          <option value="informatory">Informatory</option>
        </select>

        <input
          aria-label="Search road signs"
          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
          placeholder="Search sign name or meaning…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
      </div>

      {errorMsg && (
        <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-rose-900">
          {errorMsg}
        </p>
      )}

      {loading ? (
        <p className="text-slate-500">Loading road-sign reference…</p>
      ) : !data || data.total === 0 ? (
        <div className="rounded-xl border border-slate-200 bg-white p-6 text-slate-600">
          No verified road-sign reference entries are published yet. Staff can add signs or run the curated seed CLI.
        </div>
      ) : (
        <div className="space-y-8">
          {visibleSections.map((sec) => {
            const signs = data[sec.key] || [];
            if (signs.length === 0) return null;
            return (
              <div key={sec.key} className="space-y-3 break-inside-avoid">
                <div className="border-b border-slate-200 pb-2">
                  <h2 className="text-xl font-bold text-slate-900">
                    {sec.title} ({signs.length})
                  </h2>
                  <p className="text-xs text-slate-600">{sec.subtitle}</p>
                </div>

                <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                  {signs.map((sign) => (
                    <article
                      key={sign.id}
                      className="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-4 break-inside-avoid"
                    >
                      <div className="space-y-2">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className={`rounded px-2 py-0.5 text-xs font-semibold uppercase ${sec.badge}`}>
                            {sec.key}
                          </span>
                          {sign.road_sign_code && (
                            <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-xs text-slate-700">
                              Code: {sign.road_sign_code}
                            </span>
                          )}
                        </div>
                        <h3 className="text-base font-semibold text-slate-900">{sign.title}</h3>
                        <p className="text-sm leading-relaxed text-slate-700">
                          {sign.content_body || sign.description}
                        </p>
                      </div>

                      {(sign.source_publisher || sign.source_url) && (
                        <p className="mt-3 border-t border-slate-100 pt-2 text-xs text-slate-500">
                          Source:{' '}
                          {sign.source_url ? (
                            <a
                              href={sign.source_url}
                              target="_blank"
                              rel="noreferrer"
                              className="text-blue-700 underline"
                            >
                              {sign.source_publisher || sign.source_url}
                            </a>
                          ) : (
                            sign.source_publisher
                          )}
                        </p>
                      )}
                    </article>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}

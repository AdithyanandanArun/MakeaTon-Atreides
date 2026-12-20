import {Capacity,Special} from '../../app/Training';
import { Link, useLocation } from 'react-router-dom';
import LessonRecord from '../../app/LessonRecord'
import OpenLessons from './OpenLessons.jsx';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import './SchedulingPage.css';

const categories = [
  ['two_wheeler', 'Two-wheeler'],
  ['four_wheeler', 'Four-wheeler'],
];
const lessonKinds = [
  ['trial', 'Trial lesson'],
  ['practical', 'Practical lesson'],
];
const weekdays = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];

function dateInputValue(date) {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
}

function zonedIso(dateValue, timeValue, timeZone) {
  const [year, month, day] = dateValue.split('-').map(Number);
  const [hour, minute] = timeValue.split(':').map(Number);
  const target = Date.UTC(year, month - 1, day, hour, minute);
  const formatter = new Intl.DateTimeFormat('en-GB', {
    timeZone: timeZone || 'Asia/Kolkata',
    year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
  });
  const parts = Object.fromEntries(formatter.formatToParts(new Date(target)).map(part => [part.type, part.value]));
  const represented = Date.UTC(
    Number(parts.year), Number(parts.month) - 1, Number(parts.day),
    Number(parts.hour), Number(parts.minute), Number(parts.second),
  );
  return new Date(target - (represented - target)).toISOString();
}

function mondayOf(value) {
  const date = new Date(`${value}T12:00:00`);
  date.setDate(date.getDate() - ((date.getDay() + 6) % 7));
  return date;
}

function displayTime(value, timeZone) {
  if (!value) return 'Time pending';
  return new Intl.DateTimeFormat(undefined, {
    timeZone: timeZone || 'Asia/Kolkata', hour: 'numeric', minute: '2-digit',
  }).format(new Date(value));
}

function dateInZone(value, timeZone) {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: timeZone || 'Asia/Kolkata', year: 'numeric', month: '2-digit', day: '2-digit',
  }).formatToParts(new Date(value));
  const values = Object.fromEntries(parts.map(part => [part.type, part.value]));
  return `${values.year}-${values.month}-${values.day}`;
}

function displayDate(value, timeZone) {
  return new Intl.DateTimeFormat(undefined, {
    timeZone: timeZone || 'Asia/Kolkata', weekday: 'short', month: 'short', day: 'numeric',
  }).format(new Date(value));
}

function errorText(error) {
  return error?.message || 'The scheduling request could not be completed.';
}

function SectionHeading({ eyebrow, title, detail, action }) {
  return <div className="schedule-section-heading">
    <div>
      {eyebrow && <p className="schedule-eyebrow">{eyebrow}</p>}
      <h2>{title}</h2>
      {detail && <p>{detail}</p>}
    </div>
    {action}
  </div>;
}

function StatusPill({ status }) {
  return <span className={`schedule-status schedule-status-${status}`}>{status.replace('_', ' ')}</span>;
}

export default function SchedulingPage({ user, request }) {
  const isStudent = user?.role === 'student';
  const isInstructor = user?.role === 'instructor';
  const isStaff = ['manager', 'staff'].includes(user?.role);
  const isManager = user?.role === 'manager';
  const location = useLocation();
  const trial = isStaff ? location.state?.trial : null;
  const target = trial?.booking;
  const [tab, setTab] = useState(trial && !target ? 'book' : 'calendar');
  const [view, setView] = useState(target ? 'day' : 'week');
  const [calendarDate, setCalendarDate] = useState(() => target ? dateInZone(target.start_at, 'Asia/Kolkata') : dateInputValue(new Date()));
  const [bookings, setBookings] = useState([]);
  const [waitlist, setWaitlist] = useState([]);
  const [routes, setRoutes] = useState([]);
  const [instructors, setInstructors] = useState([]);
  const [vehicles, setVehicles] = useState([]);
  const [settings, setSettings] = useState(null);
  const [recurring, setRecurring] = useState([]);
  const [slots, setSlots] = useState([]);
  const [selectedSlot, setSelectedSlot] = useState(null);
  const [editingBooking, setEditingBooking] = useState(null);
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState('');
  const [problem, setProblem] = useState('');
  const [refreshKey, setRefreshKey] = useState(0);
  const [bookingForm, setBookingForm] = useState({
    category: trial?.category || 'two_wheeler', kind: 'trial', date: dateInputValue(new Date()),
    from: '06:00', to: '20:00', refresher: false, preferredInstructor: '', route: '', pickup: '', dropoff: '', student: trial ? String(trial.studentId) : '',
  });
  const [waitlistForm, setWaitlistForm] = useState({
    category: 'two_wheeler', kind: 'trial', date_from: dateInputValue(new Date()),
    date_to: dateInputValue(new Date()), preferred_instructor_id: '', route_id: '', pickup: '', dropoff: '',
  });
  const [scheduleForm, setScheduleForm] = useState({ weekday: '0', start_time: '06:00', end_time: '20:00', category: '' });

  const timeZone = settings?.timezone_name || 'Asia/Kolkata';
  useEffect(() => {
    if (target) setCalendarDate(dateInZone(target.start_at, timeZone));
  }, [target, timeZone]);
  useEffect(() => {
    if (target && tab === 'calendar' && !loading) {
      document.getElementById(`booking-${target.id}`)?.scrollIntoView({ block: 'center' });
    }
  }, [target, tab, bookings, loading]);
  const selectedRoute = routes.find(row => String(row.id) === bookingForm.route);
  const selectedWaitlistRoute = routes.find(row => String(row.id) === waitlistForm.route_id);
  const vehicleLabel = id => vehicles.find(row => row.id === id)?.plate || `Vehicle #${id}`;
  const instructorLabel = id => instructors.find(row => row.id === id)?.name || `Instructor #${id}`;
  const routeLabel = id => routes.find(row => row.id === id)?.name || `Route #${id}`;
  const visibleStart = useMemo(() => {
    const first = view === 'week' ? mondayOf(calendarDate) : new Date(`${calendarDate}T12:00:00`);
    return first;
  }, [calendarDate, view]);
  const visibleDays = useMemo(() => {
    const length = view === 'week' ? 7 : 1;
    return Array.from({ length }, (_, index) => {
      const day = new Date(visibleStart);
      day.setDate(day.getDate() + index);
      return day;
    });
  }, [visibleStart, view]);

  const initialized = useRef(false);
  const [stopHint, setStopHint] = useState('');
  const loadData = useCallback(async () => {
    setLoading(true);
    setProblem('');
    const start = zonedIso(dateInputValue(visibleStart), '00:00', timeZone);
    const lastDay = new Date(visibleStart);
    lastDay.setDate(lastDay.getDate() + (view === 'week' ? 7 : 1));
    const end = zonedIso(dateInputValue(lastDay), '00:00', timeZone);
    try {
      const base = [
        request(`/scheduling/bookings?start_at=${encodeURIComponent(start)}&end_at=${encodeURIComponent(end)}&limit=200`),
        request('/scheduling/settings'),
        request('/routes'),
        request('/instructors'),
        request('/fleet/vehicles?page=1&page_size=100'),
      ];
      if (!isInstructor) base.push(request('/scheduling/waitlist'));
      if (isStaff) base.push(request('/scheduling/recurring-schedules'));
      const loadDefaults = isStudent && !initialized.current;
      if (loadDefaults) base.push(request('/students/me/setup').catch(() => null));
      const results = await Promise.all(base);
      let index = 0;
      const bookingRows = results[index++];
      const settingRow = results[index++];
      const routeRows = results[index++];
      const instructorRows = results[index++];
      const vehicleRows = results[index++];
      const waitlistRows = isInstructor ? [] : results[index++];
      const scheduleRows = isStaff ? results[index] : [];
      setBookings(Array.isArray(bookingRows) ? bookingRows : bookingRows?.items || []);
      setWaitlist(Array.isArray(waitlistRows) ? waitlistRows : waitlistRows?.items || []);
      const available = Array.isArray(routeRows) ? routeRows : routeRows?.items || [];
      setRoutes(available);
      if (loadDefaults && !initialized.current) {
        const pref = results.at(-1);
        initialized.current = pref !== null;
        if (pref?.configured) {
          const route = available.find(r => r.active && r.id === pref.route_id &&
            r.categories.includes(pref.category) && r.pickups.includes(pref.pickup) && r.dropoffs.includes(pref.dropoff));
          const stops = route ? { pickup: pref.pickup, dropoff: pref.dropoff } : {};
          if (!route) setStopHint('Your preferred stops are not confirmed for a route. Choose available stops or ask the school to review your request.');
          setBookingForm(current => ({ ...current, category: pref.category, route: route ? String(route.id) : '', ...stops }));
          setWaitlistForm(current => ({ ...current, category: pref.category, route_id: route ? String(route.id) : '', ...stops }));
        }
      }
      setInstructors(Array.isArray(instructorRows) ? instructorRows : instructorRows?.items || []);
      setVehicles(Array.isArray(vehicleRows) ? vehicleRows : vehicleRows?.items || []);
      setSettings(settingRow);
      setRecurring(Array.isArray(scheduleRows) ? scheduleRows : []);
    } catch (error) {
      setProblem(errorText(error));
    } finally {
      setLoading(false);
    }
  }, [request, visibleStart, view, timeZone, isStaff, isStudent, refreshKey]);

  useEffect(() => { loadData(); }, [loadData]);

  const searchVersion = useRef(0);
  function clearSlots() {
    searchVersion.current++;
    setSelectedSlot(null);
    setSlots([]);
    setMessage('');
    setProblem('');
  }

  function patchBookingForm(field, value) {
    clearSlots();
    if (field === 'category') {
      setBookingForm(current => ({ ...current, category: value, preferredInstructor: '', route: '', pickup: '', dropoff: '' }));
      return;
    }
    setBookingForm(current => ({ ...current, [field]: value }));
  }

  function changeCalendar(delta) {
    const date = new Date(`${calendarDate}T12:00:00`);
    date.setDate(date.getDate() + delta * (view === 'week' ? 7 : 1));
    setCalendarDate(dateInputValue(date));
  }

  async function findSlots(event) {
    event.preventDefault();
    setProblem('');
    setMessage('');
    setSelectedSlot(null);
    setSlots([]);
    const version = ++searchVersion.current;
    const query = new URLSearchParams({
      category: bookingForm.category,
      kind: bookingForm.kind,
      start_at: zonedIso(bookingForm.date, bookingForm.from, timeZone),
      end_at: zonedIso(bookingForm.date, bookingForm.to, timeZone),
    });

    if (bookingForm.refresher && bookingForm.category === 'four_wheeler') query.set('refresher', 'true');
    if (bookingForm.preferredInstructor) query.set('preferred_instructor_id', bookingForm.preferredInstructor);
    if (isStaff && bookingForm.student) query.set('student_id', bookingForm.student);
    if (bookingForm.route) query.set('route_id', bookingForm.route);
    if (bookingForm.pickup) query.set('pickup', bookingForm.pickup);
    if (bookingForm.dropoff) query.set('dropoff', bookingForm.dropoff);
    try {
      const path = editingBooking
        ? `/scheduling/bookings/${editingBooking.id}/alternatives?${new URLSearchParams({start_at:query.get('start_at'),end_at:query.get('end_at')})}`
        : `/scheduling/availability?${query}`;
      const result = await request(path);
      if (version !== searchVersion.current) return;
      setSlots(Array.isArray(result) ? result : result?.items || []);
      if (!result?.length && !result?.items?.length) setMessage('No open slots in that window. Try another day or expand the time range.');
    } catch (error) {
      if (version === searchVersion.current) setProblem(errorText(error));
    }
  }

  async function confirmBooking(event) {
    event.preventDefault();
    if (!selectedSlot) {
      setProblem('Choose an available time before confirming.');
      return;
    }
    setProblem('');
    setMessage('');
    const body = {
      category: bookingForm.category,
      kind: bookingForm.kind,
      refresher: bookingForm.refresher && bookingForm.category === 'four_wheeler',
      start_at: selectedSlot.start_at,
      end_at: selectedSlot.end_at,
      instructor_id: selectedSlot.instructor_id,
      vehicle_id: selectedSlot.vehicle_id,
      route_id: bookingForm.route ? Number(bookingForm.route) : null,
      pickup: bookingForm.pickup || null,
      dropoff: bookingForm.dropoff || null,
    };
    if (isStaff && bookingForm.student) body.student_id = Number(bookingForm.student);
    try {
      if (editingBooking) {
        await request(`/scheduling/bookings/${editingBooking.id}/reschedule`, {
          method: 'PATCH',
          body: {
            start_at: selectedSlot.start_at,
            end_at: selectedSlot.end_at,
            instructor_id: selectedSlot.instructor_id,
            vehicle_id: selectedSlot.vehicle_id,
          },
        });
        setMessage('Booking moved.');
        setEditingBooking(null);
      } else {
        await request('/scheduling/bookings', { method: 'POST', body });
        setMessage('Your booking is confirmed.');
      }
      setSelectedSlot(null);
      setSlots([]);
      setCalendarDate(bookingForm.date);
      setTab('calendar');
      setRefreshKey(key => key + 1);
    } catch (error) {
      setProblem(errorText(error));
    }
  }

  async function bookingAction(booking, action, body) {
    if(action==='cancel' && !confirm(isStudent && booking.kind==='practical' ?
      'Cancelling less than 3 hours before the lesson consumes one credit. Cancel booking?' : 'Cancel this booking?')) return;
    setProblem('');
    setMessage('');
    try {
      await request(`/scheduling/bookings/${booking.id}/${action}`, {
        method: action === 'reschedule' ? 'PATCH' : 'POST', body,
      });
      setMessage(action === 'cancel' ? 'Booking cancelled.' : 'Journey updated.');
      setRefreshKey(key => key + 1);
    } catch (error) {
      setProblem(errorText(error));
    }
  }

  async function updateStatus(booking, nextStatus) {
    setProblem('');
    setMessage('');
    try {
      await request(`/scheduling/bookings/${booking.id}/status`, {
        method: 'PATCH', body: { status: nextStatus },
      });
      setMessage(nextStatus === 'completed' ? 'Lesson completed and recorded.' : `Attendance marked ${nextStatus.replace('_', ' ')}.`);
      setRefreshKey(key => key + 1);
    } catch (error) {
      setProblem(errorText(error));
    }
  }

  async function joinWaitlist(event) {
    event.preventDefault();
    setProblem('');
    setMessage('');
    const body = {
      ...waitlistForm,
      preferred_instructor_id: waitlistForm.preferred_instructor_id ? Number(waitlistForm.preferred_instructor_id) : null,
      route_id: waitlistForm.route_id ? Number(waitlistForm.route_id) : null,
    };
    try {
      await request('/scheduling/waitlist', { method: 'POST', body });
      setMessage('You are on the waitlist. We will show you an opening when one becomes available.');
      setRefreshKey(key => key + 1);
    } catch (error) {
      setProblem(errorText(error));
    }
  }

  async function acceptOffer(entry) {
    if (!entry.offered_vehicle_id) return;
    try {
      await request(`/scheduling/waitlist/${entry.id}/accept`, {
        method: 'POST', body: { vehicle_id: entry.offered_vehicle_id },
      });
      setMessage('Waitlist opening booked.');
      setRefreshKey(key => key + 1);
    } catch (error) {
      setProblem(errorText(error));
    }
  }

  async function leaveWaitlist(entry) {
    try {
      await request(`/scheduling/waitlist/${entry.id}/cancel`, { method: 'POST' });
      setMessage('Waitlist request removed.');
      setRefreshKey(key => key + 1);
    } catch (error) {
      setProblem(errorText(error));
    }
  }

  async function saveSettings(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const body = Object.fromEntries(form.entries());
    for (const key of [
      'trial_duration_minutes', 'practical_duration_minutes', 'test_duration_minutes',
      'slot_step_minutes', 'booking_horizon_days', 'minimum_notice_minutes',
      'cancellation_notice_hours', 'late_cancellation_minutes', 'max_trial_bookings',
    ]) body[key] = Number(body[key]);
    try {
      const saved = await request('/scheduling/settings', { method: 'PUT', body });
      setSettings(saved);
      setMessage('Scheduling settings saved.');
      setRefreshKey(key => key + 1);
    } catch (error) {
      setProblem(errorText(error));
    }
  }

  async function addRecurringSchedule(event) {
    event.preventDefault();
    const body = {
      ...scheduleForm,
      weekday: Number(scheduleForm.weekday),
      category: scheduleForm.category || null,
    };
    try {
      await request('/scheduling/recurring-schedules', { method: 'POST', body });
      setMessage('Weekly opening added.');
      setRefreshKey(key => key + 1);
    } catch (error) {
      setProblem(errorText(error));
    }
  }

  async function removeRecurringSchedule(row) {
    try {
      await request(`/scheduling/recurring-schedules/${row.id}`, { method: 'DELETE' });
      setMessage('Weekly opening removed.');
      setRefreshKey(key => key + 1);
    } catch (error) {
      setProblem(errorText(error));
    }
  }

  function startReschedule(booking) {
    clearSlots();
    setEditingBooking(booking);
    setBookingForm(current => ({
      ...current,
      student: '',
      category: booking.category,
      kind: booking.kind,
      date: dateInZone(booking.start_at, timeZone),
      preferredInstructor: booking.instructor_id ? String(booking.instructor_id) : '',
      route: booking.route_id ? String(booking.route_id) : '',
      pickup: booking.pickup || '',
      dropoff: booking.dropoff || '',
    }));
    setSelectedSlot(null);
    setSlots([]);
    setTab('book');
  }

  return <div className="scheduling-page">
    <header className="schedule-hero">
      <div>
        <h2>{isInstructor ? 'Your timetable' : isStudent ? 'Book a lesson' : 'Scheduling'}</h2>
      </div>
      <div className="schedule-hero-meta">
        <span className="schedule-live-dot" aria-hidden="true" />
        <span>Schedule · {timeZone}</span>
      </div>
    </header>

    <div className="schedule-summary" aria-label="Schedule summary">
      <article><span>Visible bookings</span><strong>{bookings.length}</strong><small>{view === 'week' ? 'This week' : 'Selected day'}</small></article>
      <article><span>Confirmed</span><strong>{bookings.filter(row => row.status === 'confirmed').length}</strong><small>Upcoming sessions</small></article>
      <article><span>Open waitlist</span><strong>{waitlist.filter(row => ['waiting', 'offered'].includes(row.status)).length}</strong><small>Requests to match</small></article>
    </div>

    {(message || problem) && <div className={`schedule-feedback ${problem ? 'is-error' : 'is-success'}`} role={problem ? 'alert' : 'status'}>
      <span>{problem || message}</span>
      <button type="button" className="schedule-feedback-close" aria-label="Dismiss message" onClick={() => { setProblem(''); setMessage(''); }}>×</button>
    </div>}

    {(isStaff || isInstructor) && <Capacity user={user} instructors={instructors} date={calendarDate} refresh={()=>setRefreshKey(k=>k+1)}/>}
    {!isInstructor && <Special user={user}/>}
    <nav className="schedule-tabs" aria-label="Scheduling sections">
      <button type="button" className={tab === 'calendar' ? 'is-active' : ''} onClick={() => setTab('calendar')}>Calendar</button>
      {!isInstructor && <button type="button" className={tab === 'book' ? 'is-active' : ''} onClick={() => { clearSlots(); setEditingBooking(null); setTab('book'); }}>Book a lesson</button>}
      {!isInstructor && <button type="button" className={tab === 'open' ? 'is-active' : ''} onClick={() => setTab('open')}>Shared lessons</button>}
      <button type="button" className={tab === 'waitlist' ? 'is-active' : ''} onClick={() => setTab('waitlist')}>Waitlist</button>
      {isManager && <button type="button" className={tab === 'settings' ? 'is-active' : ''} onClick={() => setTab('settings')}>Settings</button>}
    </nav>

    {tab === 'calendar' && <section className="schedule-panel" aria-labelledby="calendar-title">
      <SectionHeading
        eyebrow="LESSONS & TESTS"
        title="Timetable"
        detail={loading ? 'Refreshing schedule…' : `${bookings.length} booking${bookings.length === 1 ? '' : 's'} in this view`}
        action={<div className="schedule-calendar-controls">
          <button type="button" className="schedule-icon-button" onClick={() => changeCalendar(-1)} aria-label={`Previous ${view}`}><span aria-hidden="true">‹</span></button>
          <label className="schedule-date-control"><span className="sr-only">Choose calendar date</span><input type="date" value={calendarDate} onChange={event => setCalendarDate(event.target.value)} /></label>
          <button type="button" className="schedule-icon-button" onClick={() => changeCalendar(1)} aria-label={`Next ${view}`}><span aria-hidden="true">›</span></button>
          <div className="schedule-segment" role="group" aria-label="Calendar view">
            <button type="button" aria-pressed={view === 'day'} className={view === 'day' ? 'is-selected' : ''} onClick={() => setView('day')}>Day</button>
            <button type="button" aria-pressed={view === 'week'} className={view === 'week' ? 'is-selected' : ''} onClick={() => setView('week')}>Week</button>
          </div>
        </div>}
      />
      <div className={`schedule-calendar ${view === 'day' ? 'is-day-view' : ''}`} id="calendar-title">
        {visibleDays.map(day => {
          const key = dateInputValue(day);
          const dayBookings = bookings.filter(row => dateInZone(row.start_at, timeZone) === key);
          return <section className="schedule-day" key={key} aria-label={day.toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' })}>
            <header className="schedule-day-header">
              <span>{day.toLocaleDateString(undefined, { weekday: 'short' })}</span>
              <strong>{day.getDate()}</strong>
            </header>
            <div className="schedule-day-bookings">
              {dayBookings.length === 0 && <p className="schedule-empty-day">No bookings</p>}
              {dayBookings.map(booking => <article id={`booking-${booking.id}`} className={`schedule-booking-card kind-${booking.kind}`} key={booking.id}>
                {target?.id === booking.id && <strong>Selected trial</strong>}
                <div className="schedule-booking-topline">
                  <time dateTime={booking.start_at}>{displayTime(booking.start_at, timeZone)} – {displayTime(booking.end_at, timeZone)}</time>
                  <StatusPill status={booking.status} />
                </div>
                <h3>{booking.kind === 'practical' ? 'Practical lesson' : booking.kind === 'trial' ? 'Trial lesson' : booking.kind === 'test' ? 'Driving test' : 'Vehicle maintenance'}</h3>
                <dl>
                  <div><dt>Booking</dt><dd>#{booking.id}</dd></div>
                  <div><dt>Learning</dt><dd><LessonRecord id={booking.id} request={request}/></dd></div>
                  {booking.student_id && <div><dt>Student</dt><dd>{booking.student_name || `#${booking.student_id}`}</dd></div>}
                  {booking.instructor_id && <div><dt>Instructor</dt><dd>{booking.instructor_name || instructorLabel(booking.instructor_id)}</dd></div>}
                  <div><dt>Vehicle</dt><dd>{booking.vehicle_plate || vehicleLabel(booking.vehicle_id)} · {booking.category.replace('_', ' ')}</dd></div>
                  {booking.route_id && <div><dt>Route</dt><dd>{booking.route_name || routeLabel(booking.route_id)}</dd></div>}
                  {booking.pickup && <div><dt>Pickup</dt><dd>{booking.pickup}</dd></div>}
                  {booking.dropoff && <div><dt>Drop-off</dt><dd>{booking.dropoff}</dd></div>}
                  <div><dt>Journey</dt><dd>{booking.journey_state?.replaceAll('_',' ')}</dd></div>
                </dl>
                {booking.directions_url && <a className="desk-link" href={booking.directions_url} target="_blank" rel="noreferrer">Directions</a>}
                {booking.status==='confirmed' && ['trial','practical'].includes(booking.kind) && (isStaff || isInstructor) && ['scheduled','en_route','arrived'].includes(booking.journey_state) &&
                  <button className="desk-link" onClick={()=>bookingAction(booking,'journey',{state:({scheduled:'en_route',en_route:'arrived',arrived:'in_progress'})[booking.journey_state]})}>
                    {({scheduled:'Start pickup',en_route:'Mark arrived',arrived:'Start teaching'})[booking.journey_state]}</button>}
                {booking.status === 'confirmed' && <div className="schedule-booking-actions">
                  {(isStaff || (isStudent && booking.student_id === user.id)) && <button type="button" className="schedule-button-quiet" onClick={() => bookingAction(booking, 'cancel')}>Cancel</button>}
                  {(isStaff || (isStudent && booking.student_id === user.id)) && !isInstructor && <button type="button" className="schedule-button-quiet" onClick={() => startReschedule(booking)}>Reschedule</button>}
                  {(isStaff || (isInstructor && booking.instructor_id === user.id)) && <>
                    <button type="button" className="schedule-button-quiet" onClick={() => updateStatus(booking, 'attended')}>Mark attended</button>
                    <button type="button" className="schedule-button-quiet is-warning" onClick={() => updateStatus(booking, 'no_show')}>No-show</button>
                  </>}
                </div>}
                {booking.status === 'completed' && booking.kind === 'practical' && (isInstructor || isManager) &&
                  <Link className="underline" to={'/assessments?' + new URLSearchParams({
                    student_id: booking.student_id, vehicle_category: booking.category, lesson_id: booking.id,
                  })}>Record assessment</Link>}
                {booking.status === 'attended' && (isStaff || (isInstructor && booking.instructor_id === user.id)) && <div className="schedule-booking-actions">
                  <button type="button" className="schedule-button-primary" onClick={() => updateStatus(booking, 'completed')}>Complete lesson</button>
                </div>}
              </article>)}
            </div>
          </section>;
        })}
      </div>
      {bookings.length === 0 && <p className="schedule-empty">Nothing scheduled in this window yet.</p>}
    </section>}

    {tab === 'book' && !isInstructor && <section className="schedule-panel" aria-labelledby="booking-heading">
      <SectionHeading eyebrow="FIND A TIME" title={editingBooking ? `Move booking #${editingBooking.id}` : 'Book a lesson'} detail={`Times shown in ${timeZone}. Practical lessons require verified learner eligibility and available credits.`} />
      <form className="schedule-form" onSubmit={findSlots}>
        {stopHint && !bookingForm.route && <p>{stopHint}</p>}
        <label>Lesson type
          <select disabled={Boolean(editingBooking)} value={bookingForm.kind} onChange={event => patchBookingForm('kind', event.target.value)}>
            {lessonKinds.map(([value, label]) => <option value={value} key={value}>{label}</option>)}
            {isStaff && <option value="test">Driving test</option>}
          </select>
        </label>
        <label>Vehicle category
          <select disabled={Boolean(editingBooking)} value={bookingForm.category} onChange={event => patchBookingForm('category', event.target.value)}>
            {categories.map(([value, label]) => <option value={value} key={value}>{label}</option>)}
          </select>
        </label>
        {bookingForm.category === 'four_wheeler' && bookingForm.kind !== 'test' && <label><input type="checkbox" disabled={Boolean(editingBooking)} checked={bookingForm.refresher} onChange={event => { clearSlots(); patchBookingForm('refresher', event.target.checked); }} /> Refresher lesson (60 minutes, not shared)</label>}
        <label>Lesson date<input type="date" required value={bookingForm.date} onChange={event => patchBookingForm('date', event.target.value)} /></label>
        <label>Search from<input type="time" required value={bookingForm.from} onChange={event => patchBookingForm('from', event.target.value)} /></label>
        <label>Search until<input type="time" required value={bookingForm.to} onChange={event => patchBookingForm('to', event.target.value)} /></label>
        <label>Preferred instructor <span className="schedule-optional">Optional</span>
          <select disabled={Boolean(editingBooking)} value={bookingForm.preferredInstructor} onChange={event => patchBookingForm('preferredInstructor', event.target.value)}>
            <option value="">Any available instructor</option>
            {instructors.filter(row => row.categories?.includes(bookingForm.category) && row.active !== false).map(row => <option key={row.id} value={row.id}>{row.name || `Instructor #${row.id}`}</option>)}
          </select>
        </label>
        <label>Training route{bookingForm.kind !== 'test' && <span className="schedule-required">Required</span>}
          <select disabled={Boolean(editingBooking)} value={bookingForm.route} required={bookingForm.kind !== 'test'} onChange={event => { clearSlots(); setBookingForm(current => ({ ...current, route: event.target.value, pickup: '', dropoff: '' })); }}>
            <option value="">{bookingForm.kind === 'test' ? 'No route' : 'Choose a route'}</option>
            {routes.filter(row => row.active !== false && row.categories?.includes(bookingForm.category)).map(row => <option key={row.id} value={row.id}>{row.name}</option>)}
          </select>
        </label>
        {(bookingForm.kind !== 'test' || bookingForm.route) && <>
          <label>Pickup point
            <select required={bookingForm.kind !== 'test' || Boolean(bookingForm.route)} disabled={Boolean(editingBooking) || !selectedRoute} value={bookingForm.pickup} onChange={event => patchBookingForm('pickup', event.target.value)}>
              <option value="">{selectedRoute ? 'Choose a pickup' : 'Choose a route first'}</option>
              {(selectedRoute?.pickups || []).map(point => <option value={point} key={point}>{point}</option>)}
            </select>
          </label>
          <label>Drop-off point
            <select required={bookingForm.kind !== 'test' || Boolean(bookingForm.route)} disabled={Boolean(editingBooking) || !selectedRoute} value={bookingForm.dropoff} onChange={event => patchBookingForm('dropoff', event.target.value)}>
              <option value="">{selectedRoute ? 'Choose a drop-off' : 'Choose a route first'}</option>
              {(selectedRoute?.dropoffs || []).map(point => <option value={point} key={point}>{point}</option>)}
            </select>
          </label>
        </>}
        {trial && bookingForm.student === String(trial.studentId) && !editingBooking && <p>Student · {trial.studentName}</p>}
        {isStaff && !editingBooking && <label>Student ID<input type="number" min="1" required={bookingForm.kind !== 'test'} value={bookingForm.student} onChange={event => patchBookingForm('student', event.target.value)} /></label>}
        <div className="schedule-form-actions">
          <button className="schedule-button-primary" type="submit">Find available times</button>
          {editingBooking && <button className="schedule-button-quiet" type="button" onClick={() => { clearSlots(); setEditingBooking(null); setTab('calendar'); }}>Stop rescheduling</button>}
        </div>
      </form>

      {slots.length > 0 && <div className="schedule-slots" aria-label="Available appointments">
        <div className="schedule-slots-heading"><h3>Available starts</h3><span>{slots.length} option{slots.length === 1 ? '' : 's'}</span></div>
        <div className="schedule-slot-grid">
          {slots.map(slot => {
            const active = selectedSlot?.start_at === slot.start_at && selectedSlot?.vehicle_id === slot.vehicle_id && selectedSlot?.instructor_id === slot.instructor_id;
            return <button type="button" className={`schedule-slot ${active ? 'is-selected' : ''}`} key={`${slot.start_at}-${slot.instructor_id}-${slot.vehicle_id}`} aria-pressed={active} onClick={() => setSelectedSlot(slot)}>
              <strong>{displayTime(slot.start_at, timeZone)}</strong>
              <span>{slot.instructor_id ? instructorLabel(slot.instructor_id) : 'Instructor not required'}</span>
              <span>{vehicleLabel(slot.vehicle_id)}</span>
              {slot.preferred_instructor && <em>Preferred instructor</em>}
              {slot.preferred_time && <em>Preferred time</em>}
              {!!slot.preference_mismatches?.length && <em>Alternative · check {slot.preference_mismatches.join(", ")} before selecting</em>}
            </button>;
          })}
        </div>
      </div>}

      {selectedSlot && <form className="schedule-confirm-card" onSubmit={confirmBooking}>
        <div><p className="schedule-eyebrow">SELECTED SLOT</p><h3>{displayDate(selectedSlot.start_at, timeZone)} · {displayTime(selectedSlot.start_at, timeZone)}–{displayTime(selectedSlot.end_at, timeZone)}</h3>
          <p>{selectedSlot.category.replace('_', ' ')} · {vehicleLabel(selectedSlot.vehicle_id)}{selectedSlot.instructor_id ? ` · ${instructorLabel(selectedSlot.instructor_id)}` : ''}</p></div>
        <button type="submit" className="schedule-button-primary">{editingBooking ? 'Confirm new time' : 'Confirm booking'}</button>
      </form>}
      {slots.length === 0 && message && <p className="schedule-inline-note">{message}</p>}
    </section>}

    {tab === 'open' && !isInstructor && <OpenLessons request={request} routes={routes} timeZone={timeZone} isStaff={isStaff} onJoined={() => setRefreshKey(key => key + 1)} />}
    {tab === 'waitlist' && <section className="schedule-panel" aria-labelledby="waitlist-heading">
      <SectionHeading eyebrow="FILL CANCELLATIONS" title="Waitlist" detail="Join a date range and get a first offer when a matching slot opens." />
      {isStudent && <form className="schedule-form schedule-waitlist-form" onSubmit={joinWaitlist}>
        <label>Lesson type<select value={waitlistForm.kind} onChange={event => setWaitlistForm(current => ({ ...current, kind: event.target.value }))}>{lessonKinds.map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select></label>
        <label>Vehicle category<select value={waitlistForm.category} onChange={event => setWaitlistForm(current => ({ ...current, category: event.target.value, route_id: "", pickup: "", dropoff: "" }))}>{categories.map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select></label>
        <label>From date<input type="date" required value={waitlistForm.date_from} onChange={event => setWaitlistForm(current => ({ ...current, date_from: event.target.value }))} /></label>
        <label>Through date<input type="date" required value={waitlistForm.date_to} onChange={event => setWaitlistForm(current => ({ ...current, date_to: event.target.value }))} /></label>
        <label>Preferred instructor <span className="schedule-optional">Optional</span>
          <select value={waitlistForm.preferred_instructor_id} onChange={event => setWaitlistForm(current => ({ ...current, preferred_instructor_id: event.target.value }))}>
            <option value="">Any instructor</option>
            {instructors.filter(row => row.categories?.includes(waitlistForm.category) && row.active !== false).map(row => <option key={row.id} value={row.id}>{row.name || `Instructor #${row.id}`}</option>)}
          </select>
        </label>
        <label>Training route <span className="schedule-required">Required</span>
          <select required value={waitlistForm.route_id} onChange={event => setWaitlistForm(current => ({ ...current, route_id: event.target.value, pickup: '', dropoff: '' }))}>
            <option value="">Choose a route</option>
            {routes.filter(row => row.active !== false && row.categories?.includes(waitlistForm.category)).map(row => <option key={row.id} value={row.id}>{row.name}</option>)}
          </select>
        </label>
        <label>Pickup point
          <select required disabled={!selectedWaitlistRoute} value={waitlistForm.pickup} onChange={event => setWaitlistForm(current => ({ ...current, pickup: event.target.value }))}>
            <option value="">{selectedWaitlistRoute ? 'Choose a pickup' : 'Choose a route first'}</option>
            {(selectedWaitlistRoute?.pickups || []).map(point => <option value={point} key={point}>{point}</option>)}
          </select>
        </label>
        <label>Drop-off point
          <select required disabled={!selectedWaitlistRoute} value={waitlistForm.dropoff} onChange={event => setWaitlistForm(current => ({ ...current, dropoff: event.target.value }))}>
            <option value="">{selectedWaitlistRoute ? 'Choose a drop-off' : 'Choose a route first'}</option>
            {(selectedWaitlistRoute?.dropoffs || []).map(point => <option value={point} key={point}>{point}</option>)}
          </select>
        </label>
        <div className="schedule-form-actions"><button className="schedule-button-primary" type="submit">Join waitlist</button></div>
      </form>}
      <div className="schedule-waitlist-list">
        {waitlist.length === 0 && <p className="schedule-empty">No waitlist requests to show.</p>}
        {waitlist.map(entry => <article className="schedule-waitlist-item" key={entry.id}>
          <div><StatusPill status={entry.status} /><h3>{entry.kind} · {entry.category.replace('_', ' ')}</h3>
            <p>{entry.date_from} through {entry.date_to}{entry.preferred_instructor_id ? ` · ${instructorLabel(entry.preferred_instructor_id)}` : ''}{entry.route_id ? ` · ${routeLabel(entry.route_id)}` : ''}</p>
            {entry.offered_start_at && <p className="schedule-offer-time">Opening: {displayDate(entry.offered_start_at, timeZone)} at {displayTime(entry.offered_start_at, timeZone)}</p>}
          </div>
          <div className="schedule-waitlist-actions">
            {isStudent && entry.status === 'offered' && entry.offered_vehicle_id && <button type="button" className="schedule-button-primary" onClick={() => acceptOffer(entry)}>Book offered slot</button>}
            {isStudent && ['waiting', 'offered'].includes(entry.status) && <button type="button" className="schedule-button-quiet" onClick={() => leaveWaitlist(entry)}>Remove</button>}
            {isStaff && <span>Student #{entry.student_id}</span>}
          </div>
        </article>)}
      </div>
    </section>}

    {tab === 'settings' && isManager && <section className="schedule-panel" aria-labelledby="settings-heading">
      <SectionHeading eyebrow="MANAGER CONTROLS" title="Scheduling settings" detail="Set lesson lengths, booking limits and the weekly times students can request." />
      {settings && <form className="schedule-form" key={refreshKey} onSubmit={saveSettings}>
        <label>Time zone<input name="timezone_name" required maxLength="64" defaultValue={settings.timezone_name} /></label>
        <label>Trial duration · minutes<input name="trial_duration_minutes" type="number" min="15" max="360" required defaultValue={settings.trial_duration_minutes} /></label>
        <label>Practical duration · minutes<input name="practical_duration_minutes" type="number" min="15" max="360" required defaultValue={settings.practical_duration_minutes} /></label>
        <label>Test duration · minutes<input name="test_duration_minutes" type="number" min="15" max="360" required defaultValue={settings.test_duration_minutes} /></label>
        <label>Slot step · minutes<input name="slot_step_minutes" type="number" min="5" max="180" required defaultValue={settings.slot_step_minutes} /></label>
        <label>Booking horizon · days<input name="booking_horizon_days" type="number" min="1" max="365" required defaultValue={settings.booking_horizon_days} /></label>
        <label>Minimum notice · minutes<input name="minimum_notice_minutes" type="number" min="0" max="10080" required defaultValue={settings.minimum_notice_minutes} /></label>
        <label>Late cancellation · minutes<input name="late_cancellation_minutes" type="number" min="0" required defaultValue={settings.late_cancellation_minutes}/></label>
        <label>Reschedule notice · hours<input name="cancellation_notice_hours" type="number" min="0" max="720" required defaultValue={settings.cancellation_notice_hours} /></label>
        <label>Trial allowance per student<input name="max_trial_bookings" type="number" min="1" max="10" required defaultValue={settings.max_trial_bookings} /></label>
        <div className="schedule-form-actions"><button className="schedule-button-primary" type="submit">Save settings</button></div>
      </form>}
      <div className="schedule-recurring-section">
        <h3>Weekly opening windows</h3>
        <p>When no custom windows exist, availability defaults to 06:00–20:00 every day.</p>
        <form className="schedule-form schedule-recurring-form" onSubmit={addRecurringSchedule}>
          <label>Weekday<select value={scheduleForm.weekday} onChange={event => setScheduleForm(current => ({ ...current, weekday: event.target.value }))}>{weekdays.map((label, index) => <option value={index} key={label}>{label}</option>)}</select></label>
          <label>Opens<input type="time" required value={scheduleForm.start_time} onChange={event => setScheduleForm(current => ({ ...current, start_time: event.target.value }))} /></label>
          <label>Closes<input type="time" required value={scheduleForm.end_time} onChange={event => setScheduleForm(current => ({ ...current, end_time: event.target.value }))} /></label>
          <label>Category<select value={scheduleForm.category} onChange={event => setScheduleForm(current => ({ ...current, category: event.target.value }))}><option value="">All categories</option>{categories.map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select></label>
          <div className="schedule-form-actions"><button className="schedule-button-primary" type="submit">Add weekly window</button></div>
        </form>
        <ul className="schedule-recurring-list">
          {recurring.map(row => <li key={row.id}><span><strong>{weekdays[row.weekday]}</strong> · {row.start_time}–{row.end_time} · {row.category || 'All categories'}</span><button type="button" className="schedule-button-quiet" onClick={() => removeRecurringSchedule(row)}>Remove</button></li>)}
        </ul>
      </div>
    </section>}
  </div>;
}

export function StudentDetails({ value, routes, change }) {
  const options = routes.filter(r => r.active && r.categories.includes(value.category));
  const route = options.find(r => r.id === value.route_id);
  const field = key => ({
    value: value[key] ?? '',
    onChange: e => change({ [key]: e.target.value }),
  });
  const clearStops = { route_id: null, pickup: '', dropoff: '' };
  return <>
    <fieldset className="setup-section">
      <legend>1 · About you</legend>
      <div className="setup-pair">
        <label>Phone number<input type="tel" autoComplete="tel" required pattern="[+]?[0-9]{8,15}"
          title="Enter 8 to 15 digits, optionally starting with +" {...field('phone')} /></label>
        <label>Age in years<input type="number" inputMode="numeric" min="1" max="120" required {...field('age')} /></label>
      </div>
      <label>Home address<textarea autoComplete="street-address" required maxLength={500} rows={2} {...field('address')} /></label>
      <label>Do you have a learner’s licence?
        <select required value={String(value.has_learner_licence ?? '')}
          onChange={e => change({ has_learner_licence: e.target.value === 'true' })}>
          <option value="" disabled>Choose an answer</option>
          <option value="true">Yes, I have one</option><option value="false">No, I need to apply</option>
        </select>
      </label>
      {value.has_learner_licence && <p>Upload your licence in Documents for staff verification before practical training.</p>}
    </fieldset>
    <fieldset className="setup-section">
      <legend>2 · Your lessons</legend>
      <label>Vehicle preference<select required value={value.both ? 'both' : value.category || ''}
        onChange={e => change({ ...clearStops, both: e.target.value === 'both',
          category: e.target.value === 'both' ? 'four_wheeler' : e.target.value })}>
        <option value="" disabled>Choose a vehicle</option>
        <option value="two_wheeler">Two-wheeler</option><option value="four_wheeler">Four-wheeler</option>
        <option value="both">Both</option>
      </select></label>
      {value.both && <label>Book first<select {...field('category')} onChange={e => change({ ...clearStops, category: e.target.value })}>
        <option value="four_wheeler">Four-wheeler</option><option value="two_wheeler">Two-wheeler</option>
      </select></label>}
      <div className="setup-pair">
        <label>Transmission<select {...field('transmission')}>
          <option value="">No preference</option><option value="manual">Manual</option><option value="automatic">Automatic</option>
        </select></label>
        <label>Instructor preference<select {...field('instructor')}>
          <option value="any">No preference</option><option value="female">Female</option><option value="male">Male</option>
        </select></label>
      </div>
    </fieldset>
    <fieldset className="setup-section">
      <legend>3 · Pickup and drop-off</legend>
      <label>Preferred route<select value={route?.id ?? ''} disabled={!value.category}
        onChange={e => change({ ...clearStops, route_id: Number(e.target.value) || null })}>
        <option value="">Enter my own locations</option>
        {options.map(r => <option key={r.id} value={r.id}>{r.name}</option>)}
      </select></label>
      <p>{route ? 'These stops will be selected when you book.' : 'Custom locations need school approval. You can also enter the school as your meeting point.'}</p>
      {['pickup', 'dropoff'].map(key => <label key={key}>{key === 'pickup' ? 'Pickup point' : 'Drop-off point'}
        {route ? <select required {...field(key)}><option value="">Choose a stop</option>
          {route[key + 's'].map(point => <option key={point}>{point}</option>)}</select>
          : <input required maxLength={500} {...field(key)} />}
      </label>)}
    </fieldset>
  </>;
}

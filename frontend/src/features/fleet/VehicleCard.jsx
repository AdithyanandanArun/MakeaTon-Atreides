import { photoUrl } from './VehicleProfile';
import './VehicleCard.css';

const rupees = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', minimumFractionDigits: 0 });

function Rating({ value, reported }) {
  const label = value == null ? 'Unrated' : reported ? 'Reported' : 'Rating';
  const tone = value == null ? 'transparent' : value >= 4 ? '#16b981' : value >= 2.5 ? '#efa817' : '#ea5161';
  return <div className="vehicle-rating">
    <div role="img" aria-label={value == null ? label : label + ' ' + value + ' out of 5'}
      style={{ '--tone': tone, '--arc': (value ?? 0) * 20 + '%' }}>
      <b>{value == null ? '—' : Number(value).toFixed(1)}<small>/5</small></b>
    </div>
    {label}
  </div>;
}

export default function VehicleCard({ vehicle, score, maintenance, children }) {
  const photo = photoUrl(vehicle);
  const reported = vehicle.reported_stats;
  const car = vehicle.category === 'four_wheeler';
  const type = car ? 'Car' : 'Scooter';
  const status = !vehicle.active ? 'Inactive' : maintenance ? 'Maintenance' : 'Active';
  const efficiency = score?.components?.fuel_efficiency?.value;
  const distance = score?.distance_km;
  return <article className="vehicle-tile" aria-label={vehicle.plate}>
    {photo ? <img className="vehicle-photo" src={photo} alt={vehicle.plate} loading="lazy" /> :
      <div className={'vehicle-art ' + (car ? 'car' : 'scooter')} role="img" aria-label={type + ' illustration'} />}
    <div className="vehicle-info">
      <Rating value={score?.rating ?? reported?.rating} reported={score?.rating == null} />
      <div className="vehicle-identity">
        <strong>{vehicle.model || type}</strong>
        <span data-status={status}>{status}</span>
      </div>
      <p>{vehicle.plate} · {type}{car && vehicle.dual_control ? ' · Dual control' : ''}</p>
    </div>
    {score !== undefined && <dl className="vehicle-stats">
      <div><dt>Cost / session</dt><dd>{score?.cost_per_session == null ? '—' : rupees.format(score.cost_per_session)}</dd></div>
      <div><dt>Running cost</dt><dd>{score?.running_cost == null ? '—' : rupees.format(score.running_cost)}</dd></div>
      <div><dt>Sessions</dt><dd>{score?.session_count ?? '—'}</dd></div>
      <div><dt>Mileage</dt><dd>{efficiency == null ? '—' : efficiency + ' km/L'}</dd></div>
      <div><dt>Distance</dt><dd>{distance == null ? '—' : distance.toLocaleString('en-IN') + ' km'}</dd></div>
    </dl>}
    {reported && <dl className="vehicle-stats vehicle-reported">
      <div><dt>Source</dt><dd>Reported</dd></div>
      {reported.rating != null && <div><dt>Rating</dt><dd>{reported.rating}/5</dd></div>}
      {reported.mileage != null && <div><dt>Mileage</dt><dd>{reported.mileage} km/L</dd></div>}
      {reported.odometer != null && <div><dt>Odometer</dt><dd>{reported.odometer.toLocaleString('en-IN')} km</dd></div>}
    </dl>}
    {children && <div className="vehicle-actions">{children}</div>}
  </article>;
}

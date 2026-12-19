import './VehicleCard.css';

export default function VehicleCard({ vehicle, score, maintenance, children }) {
  const car = vehicle.category === 'four_wheeler';
  const type = car ? 'Car' : 'Scooter';
  const status = !vehicle.active ? 'Inactive' : maintenance ? 'Maintenance' : 'Active';
  const efficiency = score?.components?.fuel_efficiency?.value;
  const distance = score?.distance_km;
  return <article className="vehicle-tile" aria-label={vehicle.plate}>
    <div className={'vehicle-art ' + (car ? 'car' : 'scooter')} role="img" aria-label={type + ' illustration'} />
    <div className="vehicle-info">
      <div className="vehicle-identity">
        <strong>{vehicle.model || type}</strong>
        <span data-status={status}>{status}</span>
      </div>
      <p>{vehicle.plate} · {type}{car && vehicle.dual_control ? ' · Dual control' : ''}</p>
    </div>
    {score !== undefined && <dl className="vehicle-stats">
      <div><dt>Rating</dt><dd>{score?.score == null ? 'Unrated' : score.score + '/100'}</dd></div>
      <div><dt>Mileage</dt><dd>{efficiency == null ? '—' : efficiency + ' km/L'}</dd></div>
      <div><dt>Distance</dt><dd>{distance == null ? '—' : distance.toLocaleString('en-IN') + ' km'}</dd></div>
    </dl>}
    {children && <div className="vehicle-actions">{children}</div>}
  </article>;
}

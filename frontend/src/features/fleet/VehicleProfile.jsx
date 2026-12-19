import { useEffect, useState } from 'react';
import { baseUrl } from '../../api/client';

export function photoUrl(vehicle) {
  return vehicle?.photo_version
    ? `${baseUrl}/api/v1/fleet/vehicles/${vehicle.id}/photo?v=${vehicle.photo_version}`
    : '';
}

export async function profilePayload(form, vehicle) {
  const stats = {};
  for (const field of ['rating', 'mileage', 'odometer']) {
    if (form.get(field)) stats[field] = Number(form.get(field));
  }
  const body = {};
  if (Object.keys(stats).some(key => stats[key] !== vehicle?.reported_stats?.[key]) ||
      Object.keys(vehicle?.reported_stats || {}).some(key => vehicle.reported_stats[key] != null && !(key in stats))) {
    body.reported_stats = Object.keys(stats).length ? stats : null;
  }
  const file = form.get('photo');
  if (file?.name) {
    body.photo_data = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result);
      reader.onerror = () => reject(new Error('Could not read the photo. Choose another file.'));
      reader.readAsDataURL(file);
    });
  } else if (form.has('removePhoto')) body.photo_data = null;
  return body;
}

export function VehicleProfile({ vehicle, fieldClass, labelClass }) {
  const [preview, setPreview] = useState('');
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview); }, [preview]);
  const current = photoUrl(vehicle);
  function choose(event) {
    const input = event.target;
    const file = input.files[0];
    input.setCustomValidity(file && (file.size > 8388608 || !['image/jpeg','image/png','image/webp'].includes(file.type))
      ? 'Choose a JPEG, PNG or WebP up to 8 MB.' : '');
    if (!input.reportValidity()) return setPreview('');
    setPreview(file ? URL.createObjectURL(file) : '');
  }
  return <fieldset className="col-span-full grid min-w-0 gap-4 border-t pt-4 sm:grid-cols-3">
    <legend className="font-semibold">Vehicle photo and reported stats</legend>
    <div className="col-span-full flex flex-wrap items-center gap-4">
      {(preview || current) && <img src={preview || current} alt="Vehicle preview" className="h-24 w-36 rounded-xl object-contain" />}
      <label className={labelClass + ' min-w-0'}>Vehicle photo
        <input type="file" name="photo" accept="image/jpeg,image/png,image/webp" onChange={choose} className={fieldClass} />
        JPEG, PNG or WebP · up to 8 MB and 25 MP
      </label>
      {current && !preview && <label><input type="checkbox" name="removePhoto" /> Remove saved photo</label>}
    </div>
    <p className="col-span-full text-sm text-slate-600">Optional readings appear separately from the 90-day log totals. Clear a reading to remove it.</p>
    {[['rating','Rating out of 5',0,5],['mileage','Mileage (km/L)',0.01,250],['odometer','Odometer (km)',0,9999999]].map(([name,label,min,max]) =>
      <label className={labelClass} key={name}>{label}
        <input className={fieldClass} type="number" name={name} min={min} max={max} step={name === 'odometer' ? 1 : 0.01}
          defaultValue={vehicle?.reported_stats?.[name] ?? ''} />
      </label>)}
  </fieldset>;
}

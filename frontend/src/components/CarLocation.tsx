import type { Status } from '../api'
import { ageText } from '../format'
import { useT } from '../i18n'
import { MiniMap } from './MiniMap'
import { Hint, Section } from './ui'

/** Painel card: the car's last known position on the map, with the place it is at and the age of the position. */
export function CarLocation({ status }: { status: Status }) {
  const t = useT()
  const lat = status.car?.latitude ?? null
  const lon = status.car?.longitude ?? null
  const age = ageText(status.position_age_min)
  const where = status.place_name ? t('painel.atPlace', { place: status.place_name }) : null
  const note = [where, age && t('painel.positionAge', { age })].filter(Boolean).join(' · ')
  return (
    <Section title={t('painel.location')} action={note ? <Hint sx={{ fontSize: 12 }}>{note}</Hint> : undefined}>
      {lat !== null && lon !== null ? <MiniMap markers={[{ lat, lon }]} /> : <Hint>{t('painel.locationUnknown')}</Hint>}
    </Section>
  )
}

type Props = { label: string; reason: string }

export default function Advice({ label, reason }: Props) {
  return (
    <p className="advice-row">
      <strong className="advice" data-decision={label}>
        {label}
      </strong>{' '}
      <span>{reason}</span>
    </p>
  )
}

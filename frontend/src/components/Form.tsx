export const inputStyle =
  'w-full rounded-xl border border-input bg-card px-4 py-3 placeholder:text-muted-foreground/80 disabled:opacity-60'

export function FormError({ message }: { message?: string }) {
  // The element is always there, so screen readers announce a new message.
  return (
    <p role="alert" className="font-semibold text-destructive empty:hidden">
      {message}
    </p>
  )
}

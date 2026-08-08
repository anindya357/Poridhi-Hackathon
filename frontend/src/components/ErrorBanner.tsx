interface ErrorBannerProps {
  message: string
  title?: string
  onRetry?: () => void
}

export function ErrorBanner({ message, title = 'Something went wrong', onRetry }: ErrorBannerProps) {
  return (
    <div className="error-banner" role="alert">
      <div>
        <strong>{title}</strong>
        <p>{message}</p>
      </div>
      {onRetry && (
        <button className="button button--ghost button--small" type="button" onClick={onRetry}>
          Try again
        </button>
      )}
    </div>
  )
}

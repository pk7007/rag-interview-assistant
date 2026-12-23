import { ErrorNotice } from '@/components/ErrorNotice'
import { Button } from '@/components/ui/button'

/** Retry the failed request in place so the application and CV remain in memory. */
export function PositionLoadError({ message, retry }: { message: string; retry?: () => void }) {
  return (
    <div className="space-y-3">
      <ErrorNotice message={message} />
      {retry && (
        <Button type="button" variant="outline" className="h-11 rounded-sm px-5 text-base" onClick={retry}>
          Try again
        </Button>
      )}
    </div>
  )
}

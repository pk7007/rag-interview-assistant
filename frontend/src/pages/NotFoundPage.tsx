import { Link } from 'react-router'
import { CandidateLayout, Eyebrow } from '@/components/Layout'

export function NotFoundPage() {
  return (
    <CandidateLayout>
      <div className="space-y-4">
        <Eyebrow>Not found</Eyebrow>
        <h1 className="text-[2rem] leading-tight font-semibold text-balance">This page does not exist.</h1>
        <Link to="/" className="font-medium underline underline-offset-4">
          Back to the start
        </Link>
      </div>
    </CandidateLayout>
  )
}

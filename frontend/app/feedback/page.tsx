import { FeedbackForm } from '@/components/feedback-form'

export const metadata = { title: 'Feedback' }

export default function FeedbackPage() {
  return (
    <main className="mx-auto max-w-2xl px-5 pb-24">
      <header className="pt-8 pb-6">
        <div className="text-[11px] uppercase tracking-[0.2em] text-faint">
          Contact
        </div>
        <h1 className="pt-3 font-semibold text-display text-ink">
          Report, suggest, <span className="text-accent">ask</span>
        </h1>
        <p className="pt-3 max-w-xl text-[13px] leading-relaxed text-muted">
          Wrong number on a company page? Feature you'd use? Say it
          here — every report lands in the ops inbox and data issues
          get re-validated against the source filings.
        </p>
      </header>
      <FeedbackForm />
    </main>
  )
}

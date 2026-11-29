import { requireAdmin } from '@/lib/auth'
import BrainClient from './brain-client'

export const dynamic = 'force-dynamic'

/** Brain is an admin surface. The client component holds the state;
    this server shell is what enforces the role gate — middleware
    redirects non-admins up front, requireAdmin() is the backstop so
    a guessed URL still renders the 404, never the client bundle's
    data calls. */
export default async function BrainPage() {
  await requireAdmin()
  return <BrainClient />
}

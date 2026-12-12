import { Hammer } from 'lucide-react'
import { PageHeader } from '@/components/AppShell'
import { EmptyState } from '@/components/ui'

/** Placeholder for screens whose backend arrives in a later build phase. */
export default function Soon({ title, subtitle, phase }: { title: string; subtitle: string; phase: string }) {
  return (
    <div className="flex h-full flex-col">
      <PageHeader title={title} subtitle={subtitle} />
      <div className="flex flex-1 items-center justify-center">
        <EmptyState icon={<Hammer className="h-5 w-5" />} title="Being built" body={`This screen arrives in ${phase}.`} />
      </div>
    </div>
  )
}

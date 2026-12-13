import { useQuery } from '@tanstack/react-query'
import { BookOpen, Clock, Gavel, History, Lightbulb, ScrollText } from 'lucide-react'
import { useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { PageHeader } from '@/components/AppShell'
import { Badge, Card, ErrorState, Skeleton, type Tone } from '@/components/ui'
import { api, type KnowledgeItem } from '@/lib/api'
import { cn } from '@/lib/utils'

const KINDS: { id: string; label: string; icon: typeof BookOpen; tone: Tone }[] = [
  { id: '', label: 'Everything', icon: BookOpen, tone: 'neutral' },
  { id: 'business_rule', label: 'Business rules', icon: Gavel, tone: 'config' },
  { id: 'doc', label: 'Docs', icon: ScrollText, tone: 'enhancement' },
  { id: 'resolved_case', label: 'Resolved cases', icon: History, tone: 'ok' },
  { id: 'prd', label: 'PRDs', icon: Lightbulb, tone: 'feature' },
  { id: 'lesson', label: 'Lessons', icon: Lightbulb, tone: 'brand' },
]

export default function Knowledge() {
  const [kind, setKind] = useState('')
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ['knowledge', kind], queryFn: () => api.knowledge(kind || undefined) })
  const [open, setOpen] = useState<number | null>(null)

  return (
    <div className="flex h-full flex-col">
      <PageHeader
        title="Knowledge"
        subtitle="What the agent consults before deciding: rules, docs, past resolutions, PRDs and lessons from human corrections."
      >
        <div className="mt-6 flex flex-wrap gap-1.5">
          {KINDS.map((k) => (
            <button
              key={k.id}
              onClick={() => setKind(k.id)}
              className={cn(
                'flex h-7 items-center gap-1.5 rounded-md border px-2.5 text-[12.5px] font-medium transition-colors',
                kind === k.id ? 'border-line-strong bg-surface text-fg shadow-[var(--shadow-card)]' : 'border-transparent text-fg-muted hover:bg-fg/[0.045] hover:text-fg',
              )}
            >
              <k.icon className="h-3.5 w-3.5" /> {k.label}
            </button>
          ))}
        </div>
      </PageHeader>
      <div className="flex-1 overflow-y-auto px-4 py-5 sm:px-8 sm:py-6">
        {error && !data ? (
          <ErrorState error={error} onRetry={() => refetch()} />
        ) : isLoading ? (
          <div className="grid gap-3 md:grid-cols-2">{Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-40" />)}</div>
        ) : (
          <div className="grid grid-cols-[minmax(0,1fr)] gap-3 md:grid-cols-2 xl:grid-cols-3">
            {data?.map((k) => <KCard key={k.id} k={k} open={open === k.id} onToggle={() => setOpen(open === k.id ? null : k.id)} />)}
          </div>
        )}
      </div>
    </div>
  )
}

function KCard({ k, open, onToggle }: { k: KnowledgeItem; open: boolean; onToggle: () => void }) {
  const meta = KINDS.find((x) => x.id === k.kind) ?? KINDS[0]!
  const outdated = k.effective_to && new Date(k.effective_to) < new Date()
  return (
    <Card className={cn('flex flex-col p-4 transition-colors hover:border-line-strong', open && 'md:col-span-2 xl:col-span-3', outdated && 'opacity-70')}>
      <div className="flex items-center justify-between gap-2">
        <Badge tone={meta.tone}>{meta.label}</Badge>
        <div className="flex items-center gap-2">
          {outdated && <Badge tone="warn"><Clock className="h-3 w-3" /> Outdated</Badge>}
          <AuthorityMeter value={k.authority} />
        </div>
      </div>
      <h3 className="mt-3 text-[14.5px] font-semibold leading-snug">{k.title}</h3>
      <div className={cn('prose-chat mt-2 text-[13px] text-fg-muted', !open && 'line-clamp-4')}>
        <ReactMarkdown remarkPlugins={[remarkGfm]}>{k.body}</ReactMarkdown>
      </div>
      <div className="mt-auto flex items-center justify-between gap-3 pt-3 text-[11.5px] text-fg-subtle">
        <span className="truncate" title={k.source}>{k.source}</span>
        <button onClick={onToggle} className="shrink-0 font-medium text-brand-ink hover:underline">{open ? 'Collapse' : 'Read'}</button>
      </div>
    </Card>
  )
}

function AuthorityMeter({ value }: { value: number }) {
  return (
    <div className="flex items-center gap-1.5" title={`Authority ${value}/100: regulation > policy > wiki > chat`}>
      <div className="h-1.5 w-12 overflow-hidden rounded-full bg-fg/[0.06]">
        <div className="h-full rounded-full bg-fg/60" style={{ width: `${value}%` }} />
      </div>
      <span className="font-mono text-[10.5px] text-fg-subtle">{value}</span>
    </div>
  )
}

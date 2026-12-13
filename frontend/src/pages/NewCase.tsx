import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ArrowUp, Bug, Lightbulb, PhoneOff, Scale, Wrench } from 'lucide-react'
import { useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { Button, Kbd, Textarea } from '@/components/ui'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'

const EXAMPLES = [
  { icon: Bug, label: 'Ambiguous bug', text: 'The collection dashboard is showing incorrect numbers.' },
  { icon: Lightbulb, label: 'Ambiguous requirement', text: 'We need AI to improve agent productivity.' },
  { icon: PhoneOff, label: 'Misleading report', text: 'The system is not allowing agents to call customers after 7 PM. Please fix this.' },
  { icon: Scale, label: 'Conflicting ask', text: 'Finance needs the collection report as a real-time Excel export, not the daily CSV.' },
  { icon: Wrench, label: 'Numbers not matching', text: 'EMI schedule totals are not matching the loan amount for some customers.' },
]

export default function NewCase() {
  const { user } = useAuth()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const [text, setText] = useState('')
  const ref = useRef<HTMLTextAreaElement>(null)

  const create = useMutation({
    mutationFn: (msg: string) => api.createCase(msg),
    onSuccess: (c) => {
      qc.invalidateQueries({ queryKey: ['cases'] })
      navigate(`/cases/${c.id}`)
    },
    onError: (e) => toast.error((e as Error).message),
  })

  const submit = () => {
    if (text.trim().length >= 3) create.mutate(text.trim())
  }

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto flex max-w-[720px] flex-col px-6 pb-16 pt-[9vh]">
        <p className="text-[12.5px] text-fg-subtle">New request</p>
        <h1 className="mt-1 text-[24px] font-semibold tracking-[-0.02em]">
          What&rsquo;s getting in your way, {user?.name.split(' ')[0]}?
        </h1>
        <p className="mt-2 max-w-[560px] text-[14px] leading-relaxed text-fg-muted">
          Write it the way you&rsquo;d tell a colleague. There&rsquo;s no form: the agent asks only what it can&rsquo;t find out
          on its own, then investigates, fixes or writes the PRD, and keeps you posted until it&rsquo;s done.
        </p>

        <div className="mt-7 rounded-lg border border-line-strong bg-surface shadow-[var(--shadow-card)] transition-shadow focus-within:border-brand focus-within:shadow-[var(--shadow-glow)]">
          <Textarea
            ref={ref}
            autoFocus
            rows={5}
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) submit()
            }}
            placeholder="e.g. Customers in Jaipur stopped getting WhatsApp reminders since last week…"
            aria-label="Describe the problem"
            className="border-0 bg-transparent px-4 pt-3.5 text-[14.5px] shadow-none focus:ring-0"
          />
          <div className="flex items-center justify-between border-t border-line px-3 py-2">
            <span className="flex items-center gap-1 text-[12px] text-fg-subtle"><Kbd>Ctrl</Kbd><Kbd>Enter</Kbd><span className="ml-1">to send</span></span>
            <Button onClick={submit} loading={create.isPending} disabled={text.trim().length < 3} icon={<ArrowUp className="h-3.5 w-3.5" />}>
              Start
            </Button>
          </div>
        </div>

        <div className="mt-9">
          <div className="mb-2 text-[12.5px] font-medium text-fg-muted">Or start from one of the assignment scenarios</div>
          <div className="overflow-hidden rounded-lg border border-line bg-surface">
            {EXAMPLES.map((ex) => (
              <button
                key={ex.label}
                onClick={() => {
                  setText(ex.text)
                  ref.current?.focus()
                }}
                className="group flex w-full items-start gap-3 border-b border-line px-4 py-2.5 text-left transition-colors last:border-0 hover:bg-surface-2"
              >
                <ex.icon className="mt-0.5 h-4 w-4 shrink-0 text-fg-subtle" strokeWidth={1.75} />
                <div className="min-w-0">
                  <div className="text-[13px] font-medium text-fg">{ex.label}</div>
                  <div className="mt-0.5 text-[12.5px] leading-snug text-fg-subtle">&ldquo;{ex.text}&rdquo;</div>
                </div>
              </button>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}

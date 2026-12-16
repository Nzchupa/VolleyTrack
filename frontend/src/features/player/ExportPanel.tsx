import { useState } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, Film, Trash2, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { Button, buttonVariants } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Progress } from '@/components/ui/progress'
import { Select } from '@/components/ui/select'
import {
  ApiError,
  exportsApi,
  jobsApi,
  ralliesApi,
  type ExportOverlay,
  type ExportResolution,
  type VideoExport,
} from '@/lib/api'

import { buildExportRequest, formatClock, formatMegabytes, type RangeKind } from './exportRequest'

interface ExportPanelProps {
  videoId: string
  fps: number
  currentTime: number
  durationS: number
}

const OVERLAYS: ExportOverlay[] = ['boxes', 'skeletons', 'both', 'none']
const RESOLUTIONS: ExportResolution[] = ['source', '720', '480']

export function ExportPanel({ videoId, fps, currentTime, durationS }: ExportPanelProps) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [open, setOpen] = useState(false)
  const [overlay, setOverlay] = useState<ExportOverlay>('boxes')
  const [labels, setLabels] = useState(true)
  const [minimap, setMinimap] = useState(true)
  const [allPeople, setAllPeople] = useState(false)
  const [ball, setBall] = useState(true)
  const [resolution, setResolution] = useState<ExportResolution>('source')
  const [range, setRange] = useState<RangeKind>('all')
  const [rallyId, setRallyId] = useState('')
  const [fromS, setFromS] = useState(0)
  const [toS, setToS] = useState(0)

  const exports = useQuery({
    queryKey: ['exports', videoId],
    queryFn: () => exportsApi.list(videoId),
    // Poll only while an export is waiting or rendering.
    // DE: Nur abfragen, solange ein Export wartet oder rendert.
    refetchInterval: (query) =>
      (query.state.data ?? []).some((item) => item.status === 'queued' || item.status === 'running')
        ? 1500
        : false,
  })
  const rallies = useQuery({
    queryKey: ['rallies', videoId],
    queryFn: () => ralliesApi.list(videoId),
    enabled: open,
  })

  const refresh = () => queryClient.invalidateQueries({ queryKey: ['exports', videoId] })
  const onError = (error: unknown) =>
    toast.error(error instanceof ApiError ? error.message : t('export.failed'))

  const create = useMutation({
    mutationFn: () =>
      exportsApi.create(
        videoId,
        buildExportRequest({
          overlay,
          labels,
          minimap,
          allPeople,
          ball,
          resolution,
          range,
          rallyId,
          fromS,
          toS,
        }),
      ),
    onSuccess: () => {
      setOpen(false)
      toast.success(t('export.queued'))
      void refresh()
    },
    onError,
  })
  const cancel = useMutation({ mutationFn: jobsApi.cancel, onSuccess: refresh, onError })
  const remove = useMutation({ mutationFn: jobsApi.remove, onSuccess: refresh, onError })

  function openDialog() {
    // Start the custom range at the playhead, 30 s long.
    // DE: Den eigenen Bereich an der Abspielposition beginnen, 30 s lang.
    const start = Math.floor(currentTime)
    setFromS(start)
    setToS(Math.min(durationS || start + 30, start + 30))
    setOpen(true)
  }

  const items = exports.data ?? []
  const rallyList = rallies.data ?? []
  const invalidCustom = range === 'custom' && !(toS > fromS)
  const invalidRally = range === 'rally' && !rallyId

  return (
    <div className="space-y-2">
      <Button variant="outline" size="sm" onClick={openDialog}>
        <Film size={16} className="mr-1" />
        {t('export.button')}
      </Button>

      {items.length > 0 && (
        <ul className="space-y-2" aria-label={t('export.list')}>
          {items.map((item) => (
            <ExportRow
              key={item.id}
              item={item}
              onCancel={() => cancel.mutate(item.id)}
              onRemove={() => remove.mutate(item.id)}
            />
          ))}
        </ul>
      )}

      <Dialog open={open} onClose={() => setOpen(false)} title={t('export.title')}>
        <div className="space-y-3 text-sm">
          <label className="block space-y-1">
            <span>{t('export.overlay')}</span>
            <Select
              value={overlay}
              onChange={(event) => setOverlay(event.target.value as ExportOverlay)}
            >
              {OVERLAYS.map((value) => (
                <option key={value} value={value}>
                  {t(`export.overlays.${value}`)}
                </option>
              ))}
            </Select>
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={labels} onChange={(e) => setLabels(e.target.checked)} />
            {t('export.labels')}
          </label>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={minimap}
              onChange={(e) => setMinimap(e.target.checked)}
            />
            {t('export.minimap')}
          </label>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={allPeople}
              onChange={(e) => setAllPeople(e.target.checked)}
            />
            {t('export.allPeople')}
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={ball} onChange={(e) => setBall(e.target.checked)} />
            {t('export.ball')}
          </label>
          <label className="block space-y-1">
            <span>{t('export.resolution')}</span>
            <Select
              value={resolution}
              onChange={(event) => setResolution(event.target.value as ExportResolution)}
            >
              {RESOLUTIONS.map((value) => (
                <option key={value} value={value}>
                  {t(`export.resolutions.${value}`)}
                </option>
              ))}
            </Select>
          </label>
          <label className="block space-y-1">
            <span>{t('export.range')}</span>
            <Select value={range} onChange={(event) => setRange(event.target.value as RangeKind)}>
              <option value="all">{t('export.ranges.all')}</option>
              <option value="rally">{t('export.ranges.rally')}</option>
              <option value="custom">{t('export.ranges.custom')}</option>
            </Select>
          </label>
          {range === 'rally' && (
            <Select
              aria-label={t('export.ranges.rally')}
              value={rallyId}
              onChange={(event) => setRallyId(event.target.value)}
            >
              <option value="">{rallyList.length ? t('export.pickRally') : t('export.noRallies')}</option>
              {rallyList.map((rally, index) => (
                <option key={rally.id} value={rally.id}>
                  {t('export.rallyOption', {
                    no: index + 1,
                    from: formatClock(rally.frame_start / fps),
                    to: formatClock(rally.frame_end / fps),
                  })}
                </option>
              ))}
            </Select>
          )}
          {range === 'custom' && (
            <div className="flex items-center gap-2">
              <label className="flex flex-1 items-center gap-1">
                {t('export.from')}
                <Input
                  type="number"
                  min={0}
                  step={1}
                  value={fromS}
                  onChange={(event) => setFromS(Number(event.target.value))}
                />
              </label>
              <label className="flex flex-1 items-center gap-1">
                {t('export.to')}
                <Input
                  type="number"
                  min={0}
                  step={1}
                  value={toS}
                  onChange={(event) => setToS(Number(event.target.value))}
                />
              </label>
            </div>
          )}
          <p className="text-muted-foreground">{t('export.hint')}</p>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setOpen(false)}>
              {t('common.cancel')}
            </Button>
            <Button
              onClick={() => create.mutate()}
              disabled={create.isPending || invalidCustom || invalidRally}
            >
              {t('export.start')}
            </Button>
          </div>
        </div>
      </Dialog>
    </div>
  )
}

function ExportRow({
  item,
  onCancel,
  onRemove,
}: {
  item: VideoExport
  onCancel: () => void
  onRemove: () => void
}) {
  const { t } = useTranslation()
  const active = item.status === 'queued' || item.status === 'running'
  const range = `${formatClock(item.from_s)}–${item.to_s != null ? formatClock(item.to_s) : '…'}`
  return (
    <li className="rounded-md border border-border p-2 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">
          {item.overlay ? t(`export.overlays.${item.overlay}`) : 'MP4'} · {range}
        </span>
        <span className="text-muted-foreground">{t(`job.status.${item.status}`, item.status)}</span>
        <div className="ml-auto flex gap-1">
          {item.status === 'done' && (
            <a
              href={exportsApi.downloadUrl(item.id)}
              download
              className={buttonVariants({ variant: 'outline', size: 'sm' })}
            >
              <Download size={16} className="mr-1" />
              {t('export.download')}
              {item.size_bytes != null &&
                ` (${t('export.size', { size: formatMegabytes(item.size_bytes) })})`}
            </a>
          )}
          {active ? (
            <Button variant="outline" size="sm" onClick={onCancel} aria-label={t('job.cancel')}>
              <X size={16} />
            </Button>
          ) : (
            <Button variant="outline" size="sm" onClick={onRemove} aria-label={t('export.remove')}>
              <Trash2 size={16} />
            </Button>
          )}
        </div>
      </div>
      {active && <Progress value={item.progress * 100} className="mt-2" />}
      {item.status === 'failed' && item.error && (
        <p className="mt-1 text-destructive">{item.error}</p>
      )}
    </li>
  )
}

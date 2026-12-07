import * as Menu from '@radix-ui/react-dropdown-menu'
import {
  IconBrandVercel,
  IconCheck,
  IconChevronDown,
  IconRoute,
  IconServer,
} from '@tabler/icons-react'
import type { VlmModelOption } from './api'
import styles from './ModelPicker.module.css'

const PROVIDERS = ['aihubmix', 'vercel', 'openrouter', 'self_hosted'] as const

export function ProviderIcon({ provider }: { provider: string }) {
  if (provider === 'vercel')
    return <IconBrandVercel size={16} aria-hidden="true" />
  if (provider === 'openrouter')
    return <IconRoute size={16} aria-hidden="true" />
  if (provider === 'self_hosted')
    return <IconServer size={16} aria-hidden="true" />
  return <img src="/providers/aihubmix.png" width={16} height={16} alt="" />
}

export const providerName = (provider: string) =>
  ({
    vercel: 'Vercel AI Gateway',
    openrouter: 'OpenRouter',
    self_hosted: 'Self-hosted vLLM',
  })[provider] ?? 'AIHubMix'

export function ModelPicker({
  options,
  value,
  onChange,
}: {
  options: VlmModelOption[]
  value: string
  onChange: (value: string) => void
}) {
  const selected = options.find((option) => option.id === value)
  return (
    <Menu.Root>
      <Menu.Trigger
        className={styles.trigger}
        aria-label="Model"
        data-dropdown-trigger=""
      >
        {selected && <ProviderIcon provider={selected.provider} />}
        <span>{selected?.model || 'Choose model'}</span>
        <IconChevronDown
          size={14}
          aria-hidden="true"
          data-dropdown-chevron=""
        />
      </Menu.Trigger>
      <Menu.Portal>
        <Menu.Content
          className={styles.menu}
          sideOffset={6}
          align="start"
          data-dropdown-content=""
        >
          <Menu.RadioGroup value={value} onValueChange={onChange}>
            {PROVIDERS.filter((provider) =>
              options.some((option) => option.provider === provider),
            ).map((provider) => (
              <Menu.Group key={provider}>
                <Menu.Label className={styles.label}>
                  {providerName(provider)}
                </Menu.Label>
                {options
                  .filter((option) => option.provider === provider)
                  .map((option) => (
                    <Menu.RadioItem
                      key={option.id}
                      value={option.id}
                      className={styles.item}
                    >
                      <ProviderIcon provider={provider} />
                      <span>{option.model}</span>
                      <Menu.ItemIndicator>
                        <IconCheck size={14} />
                      </Menu.ItemIndicator>
                    </Menu.RadioItem>
                  ))}
              </Menu.Group>
            ))}
          </Menu.RadioGroup>
        </Menu.Content>
      </Menu.Portal>
    </Menu.Root>
  )
}

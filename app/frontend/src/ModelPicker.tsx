import * as Menu from '@radix-ui/react-dropdown-menu'
import {
  IconBrandVercel,
  IconCheck,
  IconChevronDown,
} from '@tabler/icons-react'
import type { VlmModelOption } from './api'
import styles from './ModelPicker.module.css'

export function ProviderIcon({ provider }: { provider: string }) {
  return provider === 'vercel' ? (
    <IconBrandVercel size={16} aria-hidden="true" />
  ) : (
    <img src="/providers/aihubmix.png" width={16} height={16} alt="" />
  )
}

export const providerName = (provider: string) =>
  provider === 'vercel' ? 'Vercel AI Gateway' : 'AIHubMix'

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
      <Menu.Trigger className={styles.trigger} aria-label="Model">
        {selected && <ProviderIcon provider={selected.provider} />}
        <span>{selected?.model || 'Choose model'}</span>
        <IconChevronDown size={14} aria-hidden="true" />
      </Menu.Trigger>
      <Menu.Portal>
        <Menu.Content className={styles.menu} sideOffset={4} align="start">
          <Menu.RadioGroup value={value} onValueChange={onChange}>
            {(['aihubmix', 'vercel'] as const).map((provider) => (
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

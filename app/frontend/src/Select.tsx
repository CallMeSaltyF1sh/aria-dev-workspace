import {
  Children,
  isValidElement,
  type ComponentProps,
  type ReactNode,
} from 'react'
import * as Primitive from '@radix-ui/react-select'
import { IconCheck, IconChevronDown, IconChevronUp } from '@tabler/icons-react'
import styles from './Select.module.css'

function textContent(node: ReactNode): string {
  return Children.toArray(node)
    .map((child) => {
      if (typeof child === 'string' || typeof child === 'number')
        return String(child)
      return isValidElement<{ children?: ReactNode }>(child)
        ? textContent(child.props.children)
        : ''
    })
    .join('')
}

function optionValue(value: string | number) {
  return `value:${String(value)}`
}

/** A shared select with styled popup, keyboard navigation and required-field state. */
export function Select({
  value,
  defaultValue,
  onValueChange,
  children,
  className,
  style,
  id,
  title,
  'aria-label': ariaLabel,
  'aria-labelledby': labelledBy,
  disabled,
  required,
}: {
  value?: string | number
  defaultValue?: string | number
  onValueChange?: (value: string) => void
  children: ReactNode
  className?: string
  style?: ComponentProps<'button'>['style']
  id?: string
  title?: string
  'aria-label'?: string
  'aria-labelledby'?: string
  disabled?: boolean
  required?: boolean
}) {
  // Disabled empty choices are placeholders; an enabled empty choice (e.g. "All") is selectable.
  const empty = Children.toArray(children).find(
    (child) =>
      isValidElement<{ value?: string | number; disabled?: boolean }>(child) &&
      child.props.value === '' &&
      child.props.disabled,
  )
  const placeholder = isValidElement<{ children?: ReactNode }>(empty)
    ? textContent(empty.props.children)
    : undefined
  const encode = (raw: string | number) =>
    raw === '' && placeholder ? '' : optionValue(raw)
  return (
    <Primitive.Root
      value={value === undefined ? undefined : encode(value)}
      defaultValue={
        defaultValue === undefined ? undefined : encode(defaultValue)
      }
      onValueChange={(next) => onValueChange?.(next.slice('value:'.length))}
      disabled={disabled}
      required={required}
    >
      <Primitive.Trigger
        id={id}
        title={title}
        aria-label={ariaLabel}
        aria-labelledby={labelledBy}
        className={`${styles.trigger}${className ? ' ' + className : ''}`}
        style={style}
        data-ui="select"
        data-dropdown-trigger=""
      >
        <Primitive.Value placeholder={placeholder} />
        <Primitive.Icon className={styles.icon}>
          <IconChevronDown
            size={14}
            aria-hidden="true"
            data-dropdown-chevron=""
          />
        </Primitive.Icon>
      </Primitive.Trigger>
      <Primitive.Portal>
        <Primitive.Content
          className={styles.content}
          data-dropdown-content=""
          position="popper"
          sideOffset={6}
          collisionPadding={8}
        >
          <Primitive.ScrollUpButton className={styles.scrollButton}>
            <IconChevronUp size={14} />
          </Primitive.ScrollUpButton>
          <Primitive.Viewport className={styles.viewport}>
            {children}
          </Primitive.Viewport>
          <Primitive.ScrollDownButton className={styles.scrollButton}>
            <IconChevronDown size={14} />
          </Primitive.ScrollDownButton>
        </Primitive.Content>
      </Primitive.Portal>
    </Primitive.Root>
  )
}

export function SelectOption({
  value,
  children,
  disabled,
}: {
  value?: string | number
  children: ReactNode
  disabled?: boolean
}) {
  return (
    <Primitive.Item
      value={optionValue(value ?? textContent(children))}
      disabled={disabled}
      className={styles.item}
    >
      <Primitive.ItemText>{children}</Primitive.ItemText>
      <Primitive.ItemIndicator className={styles.indicator}>
        <IconCheck size={14} aria-hidden="true" />
      </Primitive.ItemIndicator>
    </Primitive.Item>
  )
}

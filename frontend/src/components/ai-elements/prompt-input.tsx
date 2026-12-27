// Adapted from shadcn/ui AI Elements — Prompt Input (radix), MIT License.
// Source: https://ui.shadcn.com/docs/ai-elements/radix/prompt-input
// Changes: no "use client", no AI SDK; plain onSend/onStop props.
import * as React from "react"
import { ArrowUpIcon, FileTextIcon, PlusIcon, SquareIcon, XIcon } from "lucide-react"

import {
  Attachment,
  AttachmentAction,
  AttachmentActions,
  AttachmentContent,
  AttachmentMedia,
  AttachmentTitle,
} from "@/components/ui/attachment"
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupTextarea,
} from "@/components/ui/input-group"

export interface PromptAttachment {
  id: string
  name: string
}

export interface PromptInputProps {
  onSend: (payload: { text: string; attachments: PromptAttachment[] }) => void
  onStop?: () => void
  busy?: boolean
  disabled?: boolean
  placeholder?: string
}

export function PromptInput({
  onSend,
  onStop,
  busy = false,
  disabled = false,
  placeholder = "让 Agent 修改你的项目...",
}: PromptInputProps) {
  const [text, setText] = React.useState("")
  const [files, setFiles] = React.useState<PromptAttachment[]>([])
  const formRef = React.useRef<HTMLFormElement>(null)
  const inputRef = React.useRef<HTMLInputElement>(null)
  const canSend = text.trim().length > 0 && !disabled

  function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!canSend || busy) return
    onSend({ text: text.trim(), attachments: files })
    setText("")
    setFiles([])
  }

  function onAttach(event: React.ChangeEvent<HTMLInputElement>) {
    const selected = event.target.files
    if (!selected) return
    setFiles((current) => [
      ...current,
      ...Array.from(selected, (file) => ({
        id: crypto.randomUUID(),
        name: file.name,
      })),
    ])
    event.target.value = ""
  }

  return (
    <form ref={formRef} onSubmit={onSubmit}>
      <input
        ref={inputRef}
        type="file"
        multiple
        className="sr-only"
        tabIndex={-1}
        aria-label="Attach files"
        onChange={onAttach}
      />
      <InputGroup>
        {files.length > 0 && (
          <InputGroupAddon align="block-start" className="flex-wrap">
            {files.map((file) => (
              <Attachment key={file.id} size="sm">
                <AttachmentMedia>
                  <FileTextIcon />
                </AttachmentMedia>
                <AttachmentContent>
                  <AttachmentTitle>{file.name}</AttachmentTitle>
                </AttachmentContent>
                <AttachmentActions>
                  <AttachmentAction
                    aria-label={`Remove ${file.name}`}
                    onClick={() =>
                      setFiles((current) => current.filter((item) => item.id !== file.id))
                    }
                  >
                    <XIcon />
                  </AttachmentAction>
                </AttachmentActions>
              </Attachment>
            ))}
          </InputGroupAddon>
        )}
        <InputGroupTextarea
          value={text}
          onChange={(event) => setText(event.target.value)}
          placeholder={placeholder}
          disabled={disabled}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey) {
              event.preventDefault()
              formRef.current?.requestSubmit()
            }
          }}
          className="p-3"
        />
        <InputGroupAddon align="block-end">
          <InputGroupButton
            size="icon-sm"
            variant="outline"
            className="rounded-full"
            aria-label="Attach files"
            disabled={disabled}
            onClick={() => inputRef.current?.click()}
          >
            <PlusIcon />
          </InputGroupButton>
          {busy && onStop ? (
            <InputGroupButton
              type="button"
              size="icon-sm"
              variant="outline"
              className="ml-auto rounded-full"
              aria-label="Stop generation"
              onClick={onStop}
            >
              <SquareIcon />
            </InputGroupButton>
          ) : (
            <InputGroupButton
              type="submit"
              size="icon-sm"
              variant="default"
              className="ml-auto rounded-full"
              disabled={!canSend}
              aria-label="Send message"
            >
              <ArrowUpIcon />
            </InputGroupButton>
          )}
        </InputGroupAddon>
      </InputGroup>
    </form>
  )
}

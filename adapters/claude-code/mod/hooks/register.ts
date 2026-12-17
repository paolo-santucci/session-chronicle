import type { Register } from 'claude-code'

// Oldest Claude Code this tool is registered on.
const MINIMUM = [2, 1, 287]
const NAME = 'memory_session_context'
const TOOL = 'mcp__session-chronicle-tools__memory_session_context'

function supported(version: string): boolean {
  const found = /^(\d+)\.(\d+)\.(\d+)/.exec(version)
  if (!found) return false
  for (const [index, minimum] of MINIMUM.entries()) {
    const difference = Number(found[index + 1]) - minimum
    if (difference) return difference > 0
  }
  return true
}

const blocked = (code: string) => ({ deny: `session-chronicle: ${code}. Nothing was resolved.` })

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    const started = await next(e)
    const { version } = await $.session.version()
    if (supported(version)) {
      await $.tool.register({
        name: NAME,
        description:
          'Session Chronicle: checkpoints this session and returns its identity, semantic-summary target and factual source batches. Takes no input. Primary session only.',
        inputSchema: { type: 'object', properties: {}, additionalProperties: false },
      })
    } else {
      $.ui.log(`${NAME} needs Claude Code ${MINIMUM.join('.')} or later, found ${version}`)
    }
    return started
  })

  // tool.run sits behind the permission check: resolving a target checkpoints evidence.
  on('tool.run', { tool: TOOL }, async ($, e) => {
    if (e.agentId !== undefined) return blocked('primary_required')
    // Identity and workspace come from the engine; model input is never read.
    const workspace = await $.session.root()
    const envelope = {
      schema_version: 1,
      operation: 'context',
      context: { harness: 'claude-code', session_id: await $.session.id(), workspace, role: 'primary' },
      arguments: {},
    }
    // The installer puts this mod in skills/ beside the hook bundle that holds the core.
    const ran = await $.process.run(
      ['python3', '-B', `${$.plugin.root}/../../hooks/session-chronicle/core/chronicle.py`],
      { cwd: workspace, stdin: JSON.stringify(envelope), timeoutMs: 60_000 },
    )
    const reply = JSON.parse(ran.stdout)
    if (ran.exitCode !== 0 || reply.ok !== true) return blocked(reply.error?.code ?? 'worker_failed')
    return { result: JSON.stringify(reply.result) }
  }).catch(() => blocked('worker_unavailable_or_invalid_reply'))
}

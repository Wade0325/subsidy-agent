import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import process from 'node:process'
import { UsageError } from './options.js'

/**
 * 跑後端的 Python。依序找：指定的、環境變數 PYTHON、這份 checkout 的 backend/.venv、主 checkout 的 backend/.venv
 * （worktree 可以沒有自己的，和 .githooks/pre-commit 一樣）。
 *
 * @param {string} repoRoot
 * @param {string | null} [override]
 */
export function findPython(repoRoot, override = null) {
    const chosen = override ?? process.env.PYTHON
    if (chosen) return chosen
    const found = [repoRoot, mainCheckout(repoRoot)]
        .flatMap((root) => [['Scripts', 'python.exe'], ['bin', 'python']]
            .map((parts) => path.join(root, 'backend', '.venv', ...parts)))
        .find((candidate) => fs.existsSync(candidate))
    if (!found) {
        throw new UsageError('找不到 backend/.venv 裡的 Python：照 README 的「開發環境」一節建好後端的虛擬環境，'
            + '或用環境變數 PYTHON 指定裝了 backend/requirements.txt 的 Python')
    }
    return found
}

/** @param {string} repoRoot */
function mainCheckout(repoRoot) {
    return path.dirname(execFileSync('git', ['rev-parse', '--path-format=absolute', '--git-common-dir'],
        { cwd: repoRoot, encoding: 'utf8' }).trim())
}

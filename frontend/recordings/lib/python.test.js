import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { UsageError } from './options.js'
import { findPython } from './python.js'

let root
let main

const git = (...args) => execFileSync('git', args, { cwd: main, stdio: 'ignore' })

function addVenv(checkout) {
    const python = path.join(checkout, 'backend', '.venv', 'Scripts', 'python.exe')
    fs.mkdirSync(path.dirname(python), { recursive: true })
    fs.writeFileSync(python, '')
    return python
}

beforeEach(() => {
    vi.stubEnv('PYTHON', undefined)
    root = fs.realpathSync.native(fs.mkdtempSync(path.join(os.tmpdir(), 'find-python-')))
    main = path.join(root, 'main')
    fs.mkdirSync(main)
    git('init', '--quiet')
})

afterEach(() => {
    vi.unstubAllEnvs()
    fs.rmSync(root, { recursive: true, force: true })
})

describe('findPython：跑後端的 Python', () => {
    it('指定的優先，其次是環境變數 PYTHON，最後才是 backend/.venv', () => {
        const venv = addVenv(main)

        expect(findPython(main)).toBe(venv)
        vi.stubEnv('PYTHON', 'python3.12')
        expect(findPython(main)).toBe('python3.12')
        expect(findPython(main, '/opt/python')).toBe('/opt/python')
    })

    it('worktree 沒有自己的 .venv 時用主 checkout 的', () => {
        const venv = addVenv(main)
        const worktree = path.join(root, 'worktree')
        git('-c', 'user.name=t', '-c', 'user.email=t@example.com', 'commit', '--quiet', '--allow-empty', '-m', 'x')
        git('worktree', 'add', '--quiet', '--detach', worktree)

        expect(findPython(worktree)).toBe(venv)
        const own = addVenv(worktree)
        expect(findPython(worktree)).toBe(own)
    })

    it('都沒有時說要怎麼準備', () => {
        expect(() => findPython(main)).toThrow(UsageError)
        expect(() => findPython(main)).toThrow('README 的「開發環境」')
    })
})

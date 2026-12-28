import { spawn } from 'node:child_process'
import fs from 'node:fs'
import net from 'node:net'
import process from 'node:process'
import { setTimeout as sleep } from 'node:timers/promises'

const START_TIMEOUT = 60_000

/**
 * @param {{ python: string, repoRoot: string, repoDir: string, staticDir: string, dataDir: string,
 *   logFile: string }} options
 * @returns {Promise<{ url: string, stop: () => void }>}
 */
export async function startApp({ python, repoRoot, repoDir, staticDir, dataDir, logFile }) {
    const port = await freePort()
    const args = ['-m', 'tools.recording_app',
        '--repo', repoDir, '--port', String(port), '--data', dataDir, '--static', staticDir]
    const log = fs.openSync(logFile, 'w')
    const child = spawn(python, args, {
        cwd: repoRoot, stdio: ['ignore', log, log], env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONUNBUFFERED: '1' },
    })
    fs.closeSync(log)
    let exited = null
    child.on('exit', (code) => { exited = code ?? 'signal' })
    child.on('error', (error) => { exited = error.message })
    const url = `http://127.0.0.1:${port}`
    const deadline = Date.now() + START_TIMEOUT
    while (true) {
        if (exited !== null) throw new Error(`app 啟動失敗（${exited}）：\n${tail(logFile)}`)
        try {
            const response = await fetch(`${url}/api/health`)
            if (response.ok) break
        } catch {
            // 還沒開始聽這個埠
        }
        if (Date.now() > deadline) {
            child.kill()
            throw new Error(`app 等了 ${START_TIMEOUT / 1000} 秒還沒起來：\n${tail(logFile)}`)
        }
        await sleep(200)
    }
    return { url, stop: () => child.kill() }
}

function freePort() {
    return new Promise((resolve, reject) => {
        const server = net.createServer()
        server.on('error', reject)
        server.listen(0, '127.0.0.1', () => {
            const { port } = server.address()
            server.close(() => resolve(port))
        })
    })
}

/** @param {string} logFile */
function tail(logFile) {
    try {
        return fs.readFileSync(logFile, 'utf8').trim().split('\n').slice(-20).join('\n')
    } catch {
        return '（沒有輸出）'
    }
}

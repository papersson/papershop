// Load before the prototype in a fresh test page. Nothing leaves the browser.
(() => {
  const attempts = []
  window.sendInvite = ({ email, role }) => new Promise((resolve, reject) => {
    attempts.push({ email, role, state: 'pending', resolve, reject })
  })

  function settle(index, state) {
    const attempt = attempts[index]
    if (attempt?.state !== 'pending') throw new Error('No pending invite at index ' + index)
    attempt.state = state
    if (state === 'granted') attempt.resolve()
    else attempt.reject(new Error('Invitation failed. Try again.'))
  }

  window.inviteProbe = {
    get calls() {
      return attempts.map(({ email, role, state }) => ({ email, role, state }))
    },
    reject(index) { settle(index, 'rejected') },
    resolve(index) { settle(index, 'granted') },
    expect(email, role, ...states) {
      if (attempts.length !== states.length || attempts.some((a, i) =>
        a.email !== email || a.role !== role || a.state !== states[i])) {
        throw new Error('Unexpected invitation history: ' + JSON.stringify(this.calls))
      }
    }
  }
})()

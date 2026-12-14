import { Component } from 'react'

// A crash in one page shows a message and a way out instead of a blank screen.
export default class ErrorBoundary extends Component {
  state = { error: null }

  static getDerivedStateFromError(error) {
    return { error }
  }

  componentDidCatch(error, info) {
    console.error('CKMapper page error:', error, info?.componentStack)
  }

  render() {
    if (!this.state.error) return this.props.children
    return (
      <div className="error" role="alert">
        <strong>Something went wrong on this page.</strong>
        <p style={{ margin: '0.4rem 0' }}>{String(this.state.error.message || this.state.error)}</p>
        <button className="btn secondary" onClick={() => this.setState({ error: null })}>Try again</button>
      </div>
    )
  }
}

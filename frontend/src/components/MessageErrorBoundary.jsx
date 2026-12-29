import { Component } from "react";

class MessageErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = {
      hasError: false,
      prevFallbackText: props.fallbackText,
    };
  }

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  static getDerivedStateFromProps(props, state) {
    if (props.fallbackText !== state.prevFallbackText) {
      return {
        hasError: false,
        prevFallbackText: props.fallbackText,
      };
    }
    return null;
  }

  componentDidCatch(error, info) {
    console.error("MessageErrorBoundary caught render error:", error, info);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="whitespace-pre-wrap [overflow-wrap:anywhere]">
          {this.props.fallbackText}
        </div>
      );
    }

    return this.props.children;
  }
}

export default MessageErrorBoundary;

#!/usr/bin/env python3
"""A simple example Python script for IdleNext."""


def greet(name: str) -> str:
    """Return a greeting message.

    Args:
        name: The name to greet

    Returns:
        A greeting string
    """
    return f"Hello, {name}!"


def fibonacci(n: int) -> list:
    """Generate the first n Fibonacci numbers.

    Args:
        n: Number of Fibonacci numbers to generate

    Returns:
        List of Fibonacci numbers
    """
    if n <= 0:
        return []
    elif n == 1:
        return [0]
    elif n == 2:
        return [0, 1]

    fib = [0, 1]
    for i in range(2, n):
        fib.append(fib[i-1] + fib[i-2])
    return fib


class Calculator:
    """A simple calculator class."""

    def __init__(self):
        self.result = 0

    def add(self, x: float) -> "Calculator":
        """Add a number to the result."""
        self.result += x
        return self

    def subtract(self, x: float) -> "Calculator":
        """Subtract a number from the result."""
        self.result -= x
        return self

    def multiply(self, x: float) -> "Calculator":
        """Multiply the result by a number."""
        self.result *= x
        return self

    def divide(self, x: float) -> "Calculator":
        """Divide the result by a number."""
        if x == 0:
            raise ValueError("Cannot divide by zero")
        self.result /= x
        return self

    def clear(self) -> "Calculator":
        """Reset the result to zero."""
        self.result = 0
        return self


if __name__ == "__main__":
    # Test the greeting function
    print(greet("World"))
    print(greet("IdleNext"))

    # Test Fibonacci
    print(f"\nFirst 10 Fibonacci numbers: {fibonacci(10)}")

    # Test the calculator
    calc = Calculator()
    calc.add(10).multiply(2).subtract(5)
    print(f"\nCalculator result: {calc.result}")  # Should be 15

    # Demonstrate debugging - try setting a breakpoint here!
    for i in range(5):
        print(f"Loop iteration {i}")
    calc.add(4)
    print(calc)

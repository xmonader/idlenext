"""Snippet manager for code templates with tab stops."""

from typing import List, Dict, Optional, Tuple
from dataclasses import dataclass, field
import re


@dataclass
class TabStop:
    """Represents a tab stop in a snippet."""
    index: int  # 0 = final position, 1+ = tab order
    placeholder: str
    start: int  # Position in expanded text
    end: int


@dataclass
class Snippet:
    """Represents a code snippet template."""
    prefix: str  # Trigger text (e.g., "def")
    name: str  # Display name
    description: str
    body: str  # Template with tab stops: ${1:name}, ${2:params}, $0
    scope: str = "python"  # Language scope


@dataclass
class ExpandedSnippet:
    """Result of expanding a snippet."""
    text: str  # The expanded text to insert
    tab_stops: List[TabStop]  # Tab stops in order
    final_position: int  # Where cursor should end up after all tabs


class SnippetManager:
    """Manages code snippets and expansion."""

    def __init__(self):
        """Initialize with default snippets."""
        self._snippets: Dict[str, Snippet] = {}
        self._load_default_snippets()

    def _load_default_snippets(self) -> None:
        """Load built-in Python snippets."""
        default_snippets = [
            Snippet(
                prefix="def",
                name="Function",
                description="Define a function",
                body="def ${1:name}(${2:params}):\n\t${3:pass}$0",
            ),
            Snippet(
                prefix="defs",
                name="Function with docstring",
                description="Define a function with docstring",
                body='def ${1:name}(${2:params}):\n\t"""${3:Docstring}"""\n\t${4:pass}$0',
            ),
            Snippet(
                prefix="class",
                name="Class",
                description="Define a class",
                body="class ${1:Name}:\n\t${2:pass}$0",
            ),
            Snippet(
                prefix="classi",
                name="Class with __init__",
                description="Define a class with constructor",
                body="class ${1:Name}:\n\tdef __init__(self${2:, args}):\n\t\t${3:pass}$0",
            ),
            Snippet(
                prefix="if",
                name="If statement",
                description="If conditional",
                body="if ${1:condition}:\n\t${2:pass}$0",
            ),
            Snippet(
                prefix="ife",
                name="If-else statement",
                description="If-else conditional",
                body="if ${1:condition}:\n\t${2:pass}\nelse:\n\t${3:pass}$0",
            ),
            Snippet(
                prefix="elif",
                name="Elif clause",
                description="Elif clause",
                body="elif ${1:condition}:\n\t${2:pass}$0",
            ),
            Snippet(
                prefix="for",
                name="For loop",
                description="For loop",
                body="for ${1:item} in ${2:items}:\n\t${3:pass}$0",
            ),
            Snippet(
                prefix="fori",
                name="For loop with index",
                description="For loop with enumerate",
                body="for ${1:i}, ${2:item} in enumerate(${3:items}):\n\t${4:pass}$0",
            ),
            Snippet(
                prefix="while",
                name="While loop",
                description="While loop",
                body="while ${1:condition}:\n\t${2:pass}$0",
            ),
            Snippet(
                prefix="try",
                name="Try-except",
                description="Try-except block",
                body="try:\n\t${1:pass}\nexcept ${2:Exception} as ${3:e}:\n\t${4:pass}$0",
            ),
            Snippet(
                prefix="tryf",
                name="Try-except-finally",
                description="Try-except-finally block",
                body="try:\n\t${1:pass}\nexcept ${2:Exception} as ${3:e}:\n\t${4:pass}\nfinally:\n\t${5:pass}$0",
            ),
            Snippet(
                prefix="with",
                name="With statement",
                description="Context manager",
                body="with ${1:expr} as ${2:var}:\n\t${3:pass}$0",
            ),
            Snippet(
                prefix="witho",
                name="Open file",
                description="Open file with context manager",
                body="with open(${1:filename}, '${2:r}') as ${3:f}:\n\t${4:pass}$0",
            ),
            Snippet(
                prefix="lam",
                name="Lambda",
                description="Lambda function",
                body="lambda ${1:x}: ${2:x}$0",
            ),
            Snippet(
                prefix="lc",
                name="List comprehension",
                description="List comprehension",
                body="[${1:x} for ${2:x} in ${3:items}]$0",
            ),
            Snippet(
                prefix="lci",
                name="List comprehension with condition",
                description="Filtered list comprehension",
                body="[${1:x} for ${2:x} in ${3:items} if ${4:condition}]$0",
            ),
            Snippet(
                prefix="dc",
                name="Dict comprehension",
                description="Dictionary comprehension",
                body="{${1:k}: ${2:v} for ${3:k}, ${4:v} in ${5:items}}$0",
            ),
            Snippet(
                prefix="main",
                name="Main block",
                description="If __name__ == '__main__' block",
                body='if __name__ == "__main__":\n\t${1:main()}$0',
            ),
            Snippet(
                prefix="imp",
                name="Import",
                description="Import statement",
                body="import ${1:module}$0",
            ),
            Snippet(
                prefix="from",
                name="From import",
                description="From import statement",
                body="from ${1:module} import ${2:name}$0",
            ),
            Snippet(
                prefix="pr",
                name="Print",
                description="Print statement",
                body="print(${1:})$0",
            ),
            Snippet(
                prefix="prf",
                name="Print f-string",
                description="Print with f-string",
                body='print(f"${1:}"$0)',
            ),
            Snippet(
                prefix="ret",
                name="Return",
                description="Return statement",
                body="return ${1:}$0",
            ),
            Snippet(
                prefix="prop",
                name="Property",
                description="Property decorator",
                body="@property\ndef ${1:name}(self):\n\treturn self._${1:name}$0",
            ),
            Snippet(
                prefix="dc",
                name="Dataclass",
                description="Dataclass definition",
                body="@dataclass\nclass ${1:Name}:\n\t${2:field}: ${3:type}$0",
            ),
            Snippet(
                prefix="async",
                name="Async function",
                description="Async function definition",
                body="async def ${1:name}(${2:params}):\n\t${3:pass}$0",
            ),
            Snippet(
                prefix="await",
                name="Await",
                description="Await expression",
                body="await ${1:expr}$0",
            ),
        ]

        for snippet in default_snippets:
            self._snippets[snippet.prefix] = snippet

    def get_snippet(self, prefix: str) -> Optional[Snippet]:
        """Get a snippet by its prefix."""
        return self._snippets.get(prefix)

    def get_all_snippets(self) -> List[Snippet]:
        """Get all available snippets."""
        return list(self._snippets.values())

    def get_matching_snippets(self, prefix: str) -> List[Snippet]:
        """Get snippets matching a prefix."""
        prefix_lower = prefix.lower()
        return [s for s in self._snippets.values()
                if s.prefix.lower().startswith(prefix_lower)]

    def add_snippet(self, snippet: Snippet) -> None:
        """Add or replace a snippet."""
        self._snippets[snippet.prefix] = snippet

    def remove_snippet(self, prefix: str) -> bool:
        """Remove a snippet. Returns True if removed."""
        if prefix in self._snippets:
            del self._snippets[prefix]
            return True
        return False

    def expand(self, snippet: Snippet, indent: str = "") -> ExpandedSnippet:
        """Expand a snippet template.

        Args:
            snippet: The snippet to expand
            indent: Base indentation to apply to all lines

        Returns:
            ExpandedSnippet with text and tab stops
        """
        body = snippet.body

        # Replace \t with proper indentation (4 spaces)
        body = body.replace("\t", "    ")

        # Apply base indent to all lines except first
        lines = body.split("\n")
        if len(lines) > 1:
            lines = [lines[0]] + [indent + line for line in lines[1:]]
            body = "\n".join(lines)

        # Process tab stops by building result string and tracking positions
        tab_stops: List[TabStop] = []
        result = ""
        i = 0
        final_position = None

        while i < len(body):
            # Check for ${N:placeholder}
            if body[i:i+2] == '${':
                # Find the closing brace
                close = body.find('}', i)
                if close != -1:
                    inner = body[i+2:close]
                    if ':' in inner:
                        # ${N:placeholder}
                        parts = inner.split(':', 1)
                        try:
                            index = int(parts[0])
                            placeholder = parts[1]

                            start = len(result)
                            end = start + len(placeholder)

                            if index == 0:
                                final_position = start
                            else:
                                tab_stops.append(TabStop(
                                    index=index,
                                    placeholder=placeholder,
                                    start=start,
                                    end=end,
                                ))

                            result += placeholder
                            i = close + 1
                            continue
                        except ValueError:
                            pass
                    else:
                        # ${N} without placeholder
                        try:
                            index = int(inner)
                            start = len(result)

                            if index == 0:
                                final_position = start
                            else:
                                tab_stops.append(TabStop(
                                    index=index,
                                    placeholder="",
                                    start=start,
                                    end=start,
                                ))

                            i = close + 1
                            continue
                        except ValueError:
                            pass

            # Check for $N (simple tab stop)
            if body[i] == '$' and i + 1 < len(body) and body[i+1].isdigit():
                # Find all digits
                j = i + 1
                while j < len(body) and body[j].isdigit():
                    j += 1
                index = int(body[i+1:j])
                start = len(result)

                if index == 0:
                    final_position = start
                else:
                    tab_stops.append(TabStop(
                        index=index,
                        placeholder="",
                        start=start,
                        end=start,
                    ))

                i = j
                continue

            # Regular character
            result += body[i]
            i += 1

        # Sort tab stops by index
        tab_stops.sort(key=lambda ts: ts.index)

        # Set final position to end if $0 wasn't specified
        if final_position is None:
            final_position = len(result)

        return ExpandedSnippet(
            text=result,
            tab_stops=tab_stops,
            final_position=final_position,
        )

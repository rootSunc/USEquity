"""What `usequity` decides and does, for every interface to call: the CLI, the console, MCP.

A service takes a lake and plain arguments and returns a typed result; it
prints nothing and never exits the process. The interfaces only parse and
render, so a judgement (is a dataset current? which cells are lost?) is made
in one place.
"""

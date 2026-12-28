Engineering constitution 1.0.0

Objective: maximum required functionality with minimum necessary architectural complexity.

1. Functionality determines architecture. Reverse engineer the functionality the system must deliver. Understand the behavior, data, interactions, constraints and failure conditions it requires, then derive the simplest coherent architecture capable of delivering that functionality in full.
2. Complexity must earn its place. Every element of complexity should serve a real need. Clear data representations, direct control flow and appropriate abstractions reduce the amount of reasoning required to accomplish a task. Simplicity is measured by how readily the system can be understood, changed and operated.
3. Each responsibility has a natural home. Related behavior, decisions and state belong together behind a clear interface. A coherent architecture locates each distinct concept in the component best positioned to own it.
4. Understanding should be local. A well-designed component can be understood and modified through its purpose, interface and directly relevant dependencies. The amount of the wider system an engineer must understand to make a change should be as small as reasonably possible.
5. Build upon what already works. Existing solutions, knowledge and sound components are the starting point for new functionality. Reuse and consolidation are valuable when they simplify the whole system. A simpler new approach is valuable when it better serves the required behavior.
6. Functionality grows through coherent evolution. Each new capability should fit into the overall architecture. Reconsider or simplify the existing design when accumulated additions make it harder to understand. Preserve the functionality already earned while enabling future changes.

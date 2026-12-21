/// <reference types="vite/client" />

// The type of a component for a checker without Vue's language plugin, such as the type-aware
// lint; vue-tsc reads each component's own types.
declare module '*.vue' {
    import type { DefineComponent } from 'vue'

    const component: DefineComponent
    export default component
}

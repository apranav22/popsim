export type Answer = 'Available' | 'Blocked' | 'Unknown'
export type Check = {key:string, field:string, evidence:string}
export type Graph = {op:'all', checks:Check[], routes:{op:'any',checks:Check[]}, unresolved:boolean}
export function evaluate(graph:Graph, access:Record<string,Answer>, routes:string[], patch=''){
  const active=graph.routes.checks.filter(node=>routes.includes(node.key))
  const attempts=active.map(node=>({key:node.key,value:node.key===patch?'Available':access[node.key]||'Unknown'}))
  const route:Answer=attempts.some(node=>node.value==='Available')?'Available':
    attempts.length && attempts.every(node=>node.value==='Blocked')?'Blocked':'Unknown'
  const stages=[...graph.checks.map(node=>({key:node.key,value:access[node.key]||'Unknown'})),
    ...(graph.unresolved?[{key:'Document requirement needs review',value:'Unknown' as Answer}]:[]),
    {key:'Reach an application route',value:route}]
  const blockers=stages.filter(node=>node.value==='Blocked').map(node=>node.key)
  const firstOpen=stages.find(node=>node.value!=='Available')
  const status:Answer=blockers.length?'Blocked':firstOpen?'Unknown':'Available'
  return {status,blockers,first:firstOpen?.value==='Blocked'?firstOpen.key:undefined,stages}
}

/** 开工障碍视图的前端领域类型：与后端 /api/start-work/* 返回结构一一对应。 */

export type ObstacleItemType = '前置工序' | '签认交底' | '当班工匠'
export type ObstacleItemState = '已满足' | '缺项' | '无需' | '补办中'

export type ObstacleTask = {
  id: number
  status: string
  '责任人': string
  '关联交底id': number | null
  '关联工匠id': number | null
  '创建时间': string
  '办结时间': string
  '结果说明': string
}

export type ObstacleItem = {
  '类型': ObstacleItemType
  '标识': string
  '名称': string
  '状态': ObstacleItemState
  '说明': string
  '补办事项': ObstacleTask | null
  '交底id'?: number
  '工匠id'?: number
  '班组编号'?: string
}

export type Checklist = {
  '工序id': number | null
  '工序名称': string
  '施工区域': string
  '工序状态': string
  '已知施工区域': string[]
  '前置工序': ObstacleItem[]
  '签认交底': {
    '已签认': Record<string, unknown>[]
    '补办中': Record<string, unknown>[]
    '是否需要': boolean
    '状态': ObstacleItemState
    '说明': string
    '补办事项': ObstacleTask | null
  }
  '当班工匠': ObstacleItem[]
  '清单': ObstacleItem[]
  '缺项': ObstacleItem[]
  '缺项数量': number
  '在途补办事项': ObstacleTask[]
  '可开工': boolean
  '结论': string
}

export type ReleaseReview = {
  '排期id': number
  '核验依据': {
    id: number
    '排期id': number
    '工序名称': string
    '施工区域': string
    '核验时间': string
    '核验依据': Checklist
    '迟到补签': {
      '交底id': number
      '交底状态': string
      '是否采纳': boolean
      '说明': string
      '关联补办事项': number[]
    }[]
    '结论': string
  }
  '当前清单': Checklist
  '差异': {
    '标识': string
    '名称': string
    '原核验状态': string
    '当前状态': string
  }[]
  '仍符合原依据': boolean
  '复查说明': string
}

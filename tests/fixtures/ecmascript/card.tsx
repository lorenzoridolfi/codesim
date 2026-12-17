interface Props { item: Product; title: string }

export const Card = ({item}: Props) => <Label title={item.name} />;

export class View extends Component<Props> {
    a = (): number => 1;
    b: number = this.a();
    render(): JSX.Element { return <Card item={this.props.item} />; }
    get title(): string { return this.props.title; }
}
